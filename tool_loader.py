import ast
import importlib.util
from pathlib import Path
import shutil

from config import BASE_DIR, WORKSPACE_DIR

DRAFTS_DIR = WORKSPACE_DIR / "tool_drafts"
CUSTOM_TOOLS_DIR = BASE_DIR / "custom_tools"

DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
CUSTOM_TOOLS_DIR.mkdir(parents=True, exist_ok=True)


def _safe_tool_filename(tool_name: str) -> str:
    clean = "".join(c if c.isalnum() or c == "_" else "_" for c in tool_name.strip().lower()).strip("_")
    if not clean:
        raise ValueError("Nombre de herramienta inválido.")
    return f"{clean}.py"


def _normalize_tool_spec(raw_spec: dict) -> dict | None:
    if not isinstance(raw_spec, dict):
        return None

    # Soporta formato anidado {"type": "function", "function": {...}} y formato plano {"name": ..., "parameters": ...}
    if "function" in raw_spec and isinstance(raw_spec["function"], dict):
        fn = raw_spec["function"]
        name = fn.get("name") or raw_spec.get("name")
        description = fn.get("description", raw_spec.get("description", ""))
        parameters = fn.get("parameters", {"type": "object", "properties": {}, "additionalProperties": False})
    else:
        name = raw_spec.get("name")
        description = raw_spec.get("description", "")
        parameters = raw_spec.get("parameters", {"type": "object", "properties": {}, "additionalProperties": False})

    if not name or not isinstance(name, str):
        return None

    normalized: dict = {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": parameters,
    }
    if "strict" in raw_spec:
        normalized["strict"] = raw_spec["strict"]
    return normalized


def load_custom_tools() -> tuple[list[dict], dict]:
    specs: list[dict] = []
    handlers: dict = {}

    for path in sorted(CUSTOM_TOOLS_DIR.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module_name = f"custom_tools.{path.stem}"
        spec = importlib.util.spec_from_file_location(module_name, path)
        if not spec or not spec.loader:
            continue
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        raw_tool_spec = getattr(module, "TOOL_SPEC", None)
        run_fn = getattr(module, "run", None)
        if not isinstance(raw_tool_spec, dict) or not callable(run_fn):
            continue

        normalized_spec = _normalize_tool_spec(raw_tool_spec)
        if not normalized_spec:
            continue

        specs.append(normalized_spec)
        handlers[normalized_spec["name"]] = run_fn

    return specs, handlers


def approve_draft_tool(tool_name: str) -> dict:
    filename = _safe_tool_filename(tool_name)
    draft_path = DRAFTS_DIR / filename
    if not draft_path.exists():
        return {"ok": False, "error": f"No existe el borrador '{filename}' en {DRAFTS_DIR}."}

    source = draft_path.read_text(encoding="utf-8")
    ast.parse(source, filename=str(draft_path))

    target_path = CUSTOM_TOOLS_DIR / filename
    shutil.move(str(draft_path), str(target_path))

    try:
        load_custom_tools()
    except Exception as exc:
        # Si falla al importar o cargar, devuelve el archivo a borradores para no dejar un módulo roto activo
        if target_path.exists():
            shutil.move(str(target_path), str(draft_path))
        return {"ok": False, "error": f"Error al activar '{filename}': {exc}"}

    return {"ok": True, "installed_to": str(target_path), "tool_file": filename}


def reject_draft_tool(tool_name: str) -> dict:
    filename = _safe_tool_filename(tool_name)
    draft_path = DRAFTS_DIR / filename
    if not draft_path.exists():
        return {"ok": False, "error": f"No existe el borrador '{filename}' en {DRAFTS_DIR}."}

    draft_path.unlink()
    return {"ok": True, "discarded": filename} 
