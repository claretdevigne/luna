import asyncio
from datetime import datetime
import json
import os
from pathlib import Path
from dotenv import load_dotenv
import httpx
from openai import OpenAI

load_dotenv(Path(__file__).resolve().parent / ".env")

OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ALLOWED_CHAT_ID = int(os.environ["TELEGRAM_CHAT_ID"])

WORKSPACE_DIR = (Path.home() / "luna" / "workspace").resolve()
LISTS_DIR = WORKSPACE_DIR / "listas"
LISTS_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = WORKSPACE_DIR / "config.json"
DEFAULT_DIGEST_TIME = "08:30"

client = OpenAI(api_key=OPENAI_API_KEY)


def get_system_prompt() -> str:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""Eres Luna, un agente asistente personal enfocado en ejecutar tareas con precisión, claridad y seguridad.
Fecha y hora local actual del sistema: {now_str}.
- Resuelve encargos usando las herramientas disponibles y reporta resultados concretos.
- Nunca inventes datos ni asumas que una acción se realizó si la herramienta devolvió un error.
- Solo puedes leer o crear/editar archivos dentro de tu carpeta de trabajo autorizada ({WORKSPACE_DIR}).
- Cuando el usuario pida crear listas, agregar tareas, marcarlas como hechas, consultar pendientes, programar un recordatorio o configurar/consultar el resumen diario, usa las herramientas correspondientes.
- Si el usuario pide un recordatorio con hora relativa (ej. "en 20 minutos" o "mañana a las 9 am"), calcula la fecha y hora exacta en formato 'YYYY-MM-DD HH:MM' usando la fecha y hora local actual."""


TOOLS = [
    {
        "type": "function",
        "name": "set_daily_digest",
        "description": "Configura o consulta la hora del resumen diario automático de tareas pendientes (formato 'HH:MM', 24 horas).",
        "parameters": {
            "type": "object",
            "properties": {
                "time_hhmm": {
                    "type": ["string", "null"],
                    "description": "Hora diaria en formato 'HH:MM' (ej. '08:00' o '20:00'), o null solo para consultar la hora actual.",
                }
            },
            "required": ["time_hhmm"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "create_task_list",
        "description": "Crea una nueva lista de tareas vacía.",
        "parameters": {
            "type": "object",
            "properties": {
                "list_name": {"type": "string", "description": "Nombre de la lista, ej. 'compras' o 'proyecto_luna'."}
            },
            "required": ["list_name"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "add_task",
        "description": "Agrega una tarea a una lista existente (o la crea si no existe), con recordatorio opcional.",
        "parameters": {
            "type": "object",
            "properties": {
                "list_name": {"type": "string", "description": "Nombre de la lista."},
                "task_text": {"type": "string", "description": "Descripción de la tarea."},
                "remind_at": {
                    "type": ["string", "null"],
                    "description": "Fecha y hora del recordatorio en formato 'YYYY-MM-DD HH:MM', o null si no lleva recordatorio.",
                },
            },
            "required": ["list_name", "task_text", "remind_at"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "complete_task",
        "description": "Marca una tarea como completada usando su número de ID dentro de una lista.",
        "parameters": {
            "type": "object",
            "properties": {
                "list_name": {"type": "string", "description": "Nombre de la lista."},
                "task_id": {"type": "integer", "description": "Número de ID de la tarea."},
            },
            "required": ["list_name", "task_id"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "get_task_lists",
        "description": "Consulta todas las listas de tareas o el detalle de una lista específica.",
        "parameters": {
            "type": "object",
            "properties": {
                "list_name": {
                    "type": ["string", "null"],
                    "description": "Nombre de la lista a consultar, o null para ver todas las listas.",
                }
            },
            "required": ["list_name"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "write_note",
        "description": "Crea o actualiza una nota Markdown o de texto dentro del workspace.",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["filename", "content"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "read_note",
        "description": "Lee el contenido de una nota del workspace.",
        "parameters": {
            "type": "object",
            "properties": {"filename": {"type": "string"}},
            "required": ["filename"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "list_notes",
        "description": "Lista los archivos disponibles en el workspace.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def resolve_safe_path(filename: str) -> Path:
    clean_name = filename.lstrip("/\\")
    target = (WORKSPACE_DIR / clean_name).resolve()
    if target != WORKSPACE_DIR and WORKSPACE_DIR not in target.parents:
        raise ValueError("Acceso denegado: ruta fuera del workspace autorizado.")
    return target


def get_list_file(list_name: str) -> Path:
    slug = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in list_name.strip().lower()).strip("_")
    if not slug:
        raise ValueError("Nombre de lista inválido.")
    return resolve_safe_path(f"listas/{slug}.json")


def load_config() -> dict:
    if CONFIG_PATH.exists():
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    else:
        data = {}
    data.setdefault("daily_digest_time", DEFAULT_DIGEST_TIME)
    data.setdefault("last_daily_digest_date", None)
    return data


def save_config(data: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def build_daily_digest_text() -> str | None:
    sections = []
    total_pending = 0
    for p in sorted(LISTS_DIR.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        pending = [t for t in data.get("tareas", []) if not t.get("completada")]
        if pending:
            lines = []
            for t in pending:
                rem = f" (⏰ {t['recordatorio']})" if t.get("recordatorio") else ""
                lines.append(f"  • [#{t['id']}] {t['texto']}{rem}")
                total_pending += 1
            sections.append(f"📋 {data['nombre']}:\n" + "\n".join(lines))

    if not sections:
        return None

    return (
        f"☀️ Resumen diario de tareas ({total_pending} pendientes):\n\n"
        + "\n\n".join(sections)
    )


def execute_tool(name: str, arguments_json: str) -> str:
    try:
        args = json.loads(arguments_json) if arguments_json else {}

        if name == "set_daily_digest":
            cfg = load_config()
            time_hhmm = args.get("time_hhmm")
            if time_hhmm:
                parsed = datetime.strptime(time_hhmm.strip(), "%H:%M")
                formatted = parsed.strftime("%H:%M")
                cfg["daily_digest_time"] = formatted
                save_config(cfg)
            return json.dumps(
                {"ok": True, "daily_digest_time": cfg["daily_digest_time"]},
                ensure_ascii=False,
            )

        if name == "create_task_list":
            path = get_list_file(args["list_name"])
            if not path.exists():
                data = {"nombre": args["list_name"].strip(), "tareas": []}
                path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            return json.dumps({"ok": True, "list": args["list_name"].strip()}, ensure_ascii=False)

        if name == "add_task":
            path = get_list_file(args["list_name"])
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
            else:
                data = {"nombre": args["list_name"].strip(), "tareas": []}

            remind_at = args.get("remind_at")
            if remind_at:
                datetime.strptime(remind_at, "%Y-%m-%d %H:%M")

            next_id = max((t["id"] for t in data["tareas"]), default=0) + 1
            new_task = {
                "id": next_id,
                "texto": args["task_text"].strip(),
                "completada": False,
                "recordatorio": remind_at,
                "avisado": False,
            }
            data["tareas"].append(new_task)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            return json.dumps({"ok": True, "list": data["nombre"], "task": new_task}, ensure_ascii=False)

        if name == "complete_task":
            path = get_list_file(args["list_name"])
            if not path.exists():
                return json.dumps({"ok": False, "error": "La lista no existe."})
            data = json.loads(path.read_text(encoding="utf-8"))
            for task in data["tareas"]:
                if task["id"] == args["task_id"]:
                    task["completada"] = True
                    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                    return json.dumps({"ok": True, "completed": task}, ensure_ascii=False)
            return json.dumps({"ok": False, "error": f"No existe la tarea con ID {args['task_id']}."})

        if name == "get_task_lists":
            target_name = args.get("list_name")
            if target_name:
                path = get_list_file(target_name)
                if not path.exists():
                    return json.dumps({"ok": False, "error": "La lista no existe."})
                return json.dumps({"ok": True, "data": json.loads(path.read_text(encoding="utf-8"))}, ensure_ascii=False)

            all_lists = []
            for p in sorted(LISTS_DIR.glob("*.json")):
                all_lists.append(json.loads(p.read_text(encoding="utf-8")))
            return json.dumps({"ok": True, "lists": all_lists}, ensure_ascii=False)

        if name == "write_note":
            path = resolve_safe_path(args["filename"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(args["content"], encoding="utf-8")
            return json.dumps({"ok": True, "saved_to": str(path)})

        if name == "read_note":
            path = resolve_safe_path(args["filename"])
            if not path.exists() or not path.is_file():
                return json.dumps({"ok": False, "error": "El archivo no existe."})
            return json.dumps({"ok": True, "content": path.read_text(encoding="utf-8")})

        if name == "list_notes":
            files = [str(p.relative_to(WORKSPACE_DIR)) for p in WORKSPACE_DIR.rglob("*") if p.is_file()]
            return json.dumps({"ok": True, "files": files})

        return json.dumps({"ok": False, "error": f"Herramienta desconocida: {name}"})
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)})


async def send_telegram(chat_id: int, text: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    for i in range(0, len(text), 4000):
        chunk = text[i : i + 4000]
        async with httpx.AsyncClient(timeout=15.0) as http:
            resp = await http.post(url, json={"chat_id": chat_id, "text": chunk})
            resp.raise_for_status()


async def transcribe_telegram_voice(http: httpx.AsyncClient, file_id: str) -> str:
    base_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
    info_resp = await http.get(f"{base_url}/getFile", params={"file_id": file_id})
    info_resp.raise_for_status()
    file_path = info_resp.json()["result"]["file_path"]

    audio_resp = await http.get(f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}")
    audio_resp.raise_for_status()

    transcript = client.audio.transcriptions.create(
        model="gpt-4o-mini-transcribe",
        file=("voice.ogg", audio_resp.content, "audio/ogg"),
        language="es",
    )
    return transcript.text.strip()


async def run_luna_task(prompt: str, reasoning_effort: str = "low") -> str:
    response = client.responses.create(
        model="gpt-6-luna",
        instructions=get_system_prompt(),
        input=prompt,
        tools=TOOLS,
        reasoning={"effort": reasoning_effort},
        background=True,
    )

    while True:
        await asyncio.sleep(2)
        current = client.responses.retrieve(response.id)

        if current.status in ("queued", "in_progress"):
            continue

        if current.status == "failed":
            return f"La tarea ({current.id}) falló."

        tool_calls = [item for item in current.output if getattr(item, "type", None) == "function_call"]

        if tool_calls:
            tool_outputs = []
            for call in tool_calls:
                print(f"[Luna] Herramienta: {call.name}({call.arguments})")
                result = execute_tool(call.name, call.arguments)
                tool_outputs.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": result,
                    }
                )

            response = client.responses.create(
                model="gpt-6-luna",
                instructions=get_system_prompt(),
                previous_response_id=current.id,
                input=tool_outputs,
                tools=TOOLS,
                reasoning={"effort": reasoning_effort},
                background=True,
            )
            continue

        return current.output_text or "Tarea completada sin mensaje de texto."


async def reminder_loop() -> None:
    while True:
        try:
            now = datetime.now()

            # 1. Recordatorios puntuales por tarea
            for path in LISTS_DIR.glob("*.json"):
                data = json.loads(path.read_text(encoding="utf-8"))
                changed = False
                for task in data.get("tareas", []):
                    remind_str = task.get("recordatorio")
                    if not task.get("completada") and remind_str and not task.get("avisado"):
                        due_dt = datetime.strptime(remind_str, "%Y-%m-%d %H:%M")
                        if now >= due_dt:
                            await send_telegram(
                                ALLOWED_CHAT_ID,
                                f"⏰ Recordatorio ({data['nombre']} #{task['id']}):\n{task['texto']}",
                            )
                            task["avisado"] = True
                            changed = True
                if changed:
                    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

            # 2. Resumen diario automático de tareas pendientes
            cfg = load_config()
            today_str = now.strftime("%Y-%m-%d")
            current_hhmm = now.strftime("%H:%M")
            if (
                current_hhmm >= cfg["daily_digest_time"]
                and cfg.get("last_daily_digest_date") != today_str
            ):
                digest_msg = build_daily_digest_text()
                if digest_msg:
                    await send_telegram(ALLOWED_CHAT_ID, digest_msg)
                cfg["last_daily_digest_date"] = today_str
                save_config(cfg)

        except Exception as exc:
            print(f"[Error recordatorios] {exc}")
        await asyncio.sleep(30)


async def poll_telegram() -> None:
    offset: int | None = None
    base_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
    print(f"[Luna] Escuchando texto y voz de chat_id={ALLOWED_CHAT_ID}...")

    async with httpx.AsyncClient(timeout=40.0) as http:
        while True:
            try:
                params = {"timeout": 25}
                if offset is not None:
                    params["offset"] = offset

                resp = await http.get(f"{base_url}/getUpdates", params=params)
                resp.raise_for_status()
                data = resp.json()

                if not data.get("ok"):
                    await asyncio.sleep(3)
                    continue

                for update in data.get("result", []):
                    offset = update["update_id"] + 1
                    message = update.get("message") or update.get("edited_message")
                    if not message:
                        continue

                    chat_id = message.get("chat", {}).get("id")
                    if chat_id != ALLOWED_CHAT_ID:
                        continue

                    text = message.get("text")
                    voice = message.get("voice")

                    if voice and not text:
                        await send_telegram(chat_id, "🎙️ Escuchando nota de voz...")
                        text = await transcribe_telegram_voice(http, voice["file_id"])
                        print(f"[Voz transcrita]: {text}")

                    if not text:
                        continue

                    if text.strip() == "/start":
                        await send_telegram(
                            chat_id,
                            "🌙 Luna lista. Mándame texto o nota de voz para crear listas, tareas o recordatorios.",
                        )
                        continue

                    print(f"[Telegram] Encargo: {text}")
                    reply = await run_luna_task(text, reasoning_effort="low")
                    await send_telegram(chat_id, f"🌙 Luna:\n\n{reply}")

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"[Error polling] {exc}")
                await asyncio.sleep(5)


async def main() -> None:
    await asyncio.gather(poll_telegram(), reminder_loop())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[Luna] Detenida por el usuario.")