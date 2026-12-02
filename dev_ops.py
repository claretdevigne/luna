import json
from pathlib import Path
import re
import shutil
import subprocess

from config import WORKSPACE_DIR, resolve_safe_path

FILE_DRAFTS_DIR = (WORKSPACE_DIR / "file_drafts").resolve()
FILE_DRAFTS_DIR.mkdir(parents=True, exist_ok=True)

MAX_OUTPUT_CHARS = 4000
DEFAULT_TIMEOUT_SEC = 20

SENSITIVE_PATTERNS = [
    r"\bsudo\b",
    r"\bsu\b",
    r"\bapt(-get)?\b",
    r"\bsystemctl\b",
    r"\brm\b",
    r"\bmv\b",
    r"\bcp\b",
    r"\bchmod\b",
    r"\bchown\b",
    r"\bkill(all)?\b",
    r"\bpkill\b",
    r"\breboot\b",
    r"\bshutdown\b",
    r"\bdd\b",
    r"\bmkfs\b",
    r"\bpip\s+install\b",
    r"\bnpm\s+install\s+-g\b",
    r"\bgit\s+(push|reset\s+--hard|clean|checkout\s+--)\b",
    r">\s*/",
    r"\.\./",
]


def _clean_rel_path(filename: str) -> str:
    if not isinstance(filename, str) or not filename.strip():
        raise ValueError("La ruta del archivo no puede estar vacía.")
    clean = filename.lstrip("/\\")
    if clean.startswith("file_drafts/") or clean == "file_drafts":
        raise ValueError("No puedes usar 'file_drafts' como ruta destino.")
    return clean


def _resolve_draft_path(filename: str) -> Path:
    clean = _clean_rel_path(filename)
    target = (FILE_DRAFTS_DIR / clean).resolve()
    if target != FILE_DRAFTS_DIR and FILE_DRAFTS_DIR not in target.parents:
        raise ValueError("Ruta de borrador fuera del directorio de borradores.")
    return target


def _resolve_target_path(filename: str) -> Path:
    clean = _clean_rel_path(filename)
    target = resolve_safe_path(clean)
    if target == FILE_DRAFTS_DIR or FILE_DRAFTS_DIR in target.parents:
        raise ValueError("Ruta inválida dentro de borradores.")
    return target


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncado, total {len(text)} caracteres]"


def _needs_command_approval(command: str) -> tuple[bool, str | None]:
    for pattern in SENSITIVE_PATTERNS:
        if re.search(pattern, command, flags=re.IGNORECASE):
            return True, f"Coincide con patrón sensible ({pattern})."
    # Detecta rutas absolutas que no empiecen dentro de WORKSPACE_DIR
    abs_paths = re.findall(r"(?:^|\s)(/[^\s\"']+)", command)
    ws_str = str(WORKSPACE_DIR)
    for p in abs_paths:
        if not p.startswith(ws_str):
            return True, f"Referencia a ruta fuera del workspace: {p}"
    return False, None


def list_file_drafts() -> list[str]:
    if not FILE_DRAFTS_DIR.exists():
        return []
    return [
        str(p.relative_to(FILE_DRAFTS_DIR))
        for p in sorted(FILE_DRAFTS_DIR.rglob("*"))
        if p.is_file()
    ]


def propose_file(filename: str, content: str, summary: str = "") -> dict:
    target_path = _resolve_target_path(filename)
    draft_path = _resolve_draft_path(filename)
    draft_path.parent.mkdir(parents=True, exist_ok=True)
    draft_path.write_text(content, encoding="utf-8")

    existed_before = target_path.exists()
    return {
        "ok": True,
        "status": "pending_approval",
        "filename": _clean_rel_path(filename),
        "draft_path": str(draft_path),
        "target_path": str(target_path),
        "is_new_file": not existed_before,
        "summary": summary.strip(),
        "content": content,
    }


def approve_file(filename: str) -> dict:
    draft_path = _resolve_draft_path(filename)
    target_path = _resolve_target_path(filename)

    if not draft_path.exists() or not draft_path.is_file():
        return {
            "ok": False,
            "error": f"No existe un borrador pendiente para '{_clean_rel_path(filename)}'.",
            "pending_drafts": list_file_drafts(),
        }

    content = draft_path.read_text(encoding="utf-8")
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(content, encoding="utf-8")
    draft_path.unlink()

    # Limpia carpetas vacías dentro de FILE_DRAFTS_DIR
    parent = draft_path.parent
    while parent != FILE_DRAFTS_DIR and parent.exists():
        try:
            parent.rmdir()
            parent = parent.parent
        except OSError:
            break

    return {
        "ok": True,
        "status": "saved",
        "filename": _clean_rel_path(filename),
        "saved_to": str(target_path),
    }


def reject_file(filename: str) -> dict:
    draft_path = _resolve_draft_path(filename)
    if not draft_path.exists() or not draft_path.is_file():
        return {
            "ok": False,
            "error": f"No existe un borrador pendiente para '{_clean_rel_path(filename)}'.",
            "pending_drafts": list_file_drafts(),
        }

    draft_path.unlink()
    parent = draft_path.parent
    while parent != FILE_DRAFTS_DIR and parent.exists():
        try:
            parent.rmdir()
            parent = parent.parent
        except OSError:
            break

    return {
        "ok": True,
        "status": "discarded",
        "filename": _clean_rel_path(filename),
    }


def run_command(command: str, timeout_sec: int = DEFAULT_TIMEOUT_SEC, confirm: bool = False) -> dict:
    if not isinstance(command, str) or not command.strip():
        return {"ok": False, "error": "El comando no puede estar vacío."}

    if not isinstance(timeout_sec, int) or not (1 <= timeout_sec <= 120):
        return {"ok": False, "error": "'timeout_sec' debe ser un entero entre 1 y 120."}

    needs_approval, reason = _needs_command_approval(command)
    if needs_approval and not confirm:
        return {
            "ok": False,
            "status": "requires_approval",
            "command": command,
            "reason": reason,
            "message": "Este comando requiere tu aprobación explícita antes de ejecutarse.",
        }

    try:
        proc = subprocess.run(
            ["bash", "-lc", command],
            cwd=str(WORKSPACE_DIR),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        return {
            "ok": proc.returncode == 0,
            "command": command,
            "cwd": str(WORKSPACE_DIR),
            "returncode": proc.returncode,
            "stdout": _truncate(proc.stdout),
            "stderr": _truncate(proc.stderr),
        }
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "command": command,
            "error": f"Tiempo de ejecución agotado ({timeout_sec}s).",
        }
    except Exception as exc:
        return {
            "ok": False,
            "command": command,
            "error": str(exc),
        }
