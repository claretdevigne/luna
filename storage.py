from datetime import datetime
import json
from pathlib import Path

from config import LISTS_DIR, WORKSPACE_DIR, load_config, resolve_safe_path, save_config


def get_list_file(list_name: str) -> Path:
    slug = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in list_name.strip().lower()).strip("_")
    if not slug:
        raise ValueError("Nombre de lista inválido.")
    return resolve_safe_path(f"listas/{slug}.json")


def set_daily_digest(time_hhmm: str | None) -> dict:
    cfg = load_config()
    if time_hhmm:
        parsed = datetime.strptime(time_hhmm.strip(), "%H:%M")
        cfg["daily_digest_time"] = parsed.strftime("%H:%M")
        save_config(cfg)
    return {"ok": True, "daily_digest_time": cfg["daily_digest_time"]}


def create_task_list(list_name: str) -> dict:
    path = get_list_file(list_name)
    if not path.exists():
        data = {"nombre": list_name.strip(), "tareas": []}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "list": list_name.strip()}


def add_task(list_name: str, task_text: str, remind_at: str | None) -> dict:
    path = get_list_file(list_name)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {"nombre": list_name.strip(), "tareas": []}

    if remind_at:
        datetime.strptime(remind_at, "%Y-%m-%d %H:%M")

    next_id = max((t["id"] for t in data["tareas"]), default=0) + 1
    new_task = {
        "id": next_id,
        "texto": task_text.strip(),
        "completada": False,
        "recordatorio": remind_at,
        "avisado": False,
    }
    data["tareas"].append(new_task)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "list": data["nombre"], "task": new_task}


def complete_task(list_name: str, task_id: int) -> dict:
    path = get_list_file(list_name)
    if not path.exists():
        return {"ok": False, "error": "La lista no existe."}
    data = json.loads(path.read_text(encoding="utf-8"))
    for task in data["tareas"]:
        if task["id"] == task_id:
            task["completada"] = True
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            return {"ok": True, "completed": task}
    return {"ok": False, "error": f"No existe la tarea con ID {task_id}."}


def get_task_lists(list_name: str | None) -> dict:
    if list_name:
        path = get_list_file(list_name)
        if not path.exists():
            return {"ok": False, "error": "La lista no existe."}
        return {"ok": True, "data": json.loads(path.read_text(encoding="utf-8"))}

    all_lists = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(LISTS_DIR.glob("*.json"))]
    return {"ok": True, "lists": all_lists}


def write_note(filename: str, content: str) -> dict:
    path = resolve_safe_path(filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return {"ok": True, "saved_to": str(path)}


def read_note(filename: str) -> dict:
    path = resolve_safe_path(filename)
    if not path.exists() or not path.is_file():
        return {"ok": False, "error": "El archivo no existe."}
    return {"ok": True, "content": path.read_text(encoding="utf-8")}


def list_notes() -> dict:
    files = [str(p.relative_to(WORKSPACE_DIR)) for p in WORKSPACE_DIR.rglob("*") if p.is_file()]
    return {"ok": True, "files": files}