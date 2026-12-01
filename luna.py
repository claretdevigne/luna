import asyncio
import json
import os
from pathlib import Path
from dotenv import load_dotenv
import httpx
from openai import OpenAI

load_dotenv(Path(__file__).resolve().parent / ".env")

OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

WORKSPACE_DIR = (Path.home() / "luna" / "workspace").resolve()
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

SYSTEM_PROMPT = f"""Eres Luna, un agente asistente personal enfocado en ejecutar tareas con precisión, claridad y seguridad.
- Tu objetivo es resolver encargos paso a paso usando las herramientas disponibles y reportar resultados concretos y accionables.
- Nunca inventes datos ni asumas que una acción se realizó si la herramienta devolvió un error.
- Solo puedes leer o crear/editar notas dentro de tu carpeta de trabajo autorizada ({WORKSPACE_DIR}).
- Si una tarea requiere modificar archivos importantes, enviar comunicaciones externas o ejecutar acciones en el equipo local del usuario, detente y solicita confirmación explícita antes de continuar.
- Al finalizar una tarea en segundo plano, entrega un resumen claro y directo."""

TOOLS = [
    {
        "type": "function",
        "name": "write_note",
        "description": "Crea o actualiza una nota de texto o Markdown dentro de la carpeta de trabajo de Luna.",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {
                    "type": "string",
                    "description": "Nombre del archivo, por ejemplo 'ideas.md' o 'resumen.txt'."
                },
                "content": {
                    "type": "string",
                    "description": "Contenido completo a guardar en la nota."
                }
            },
            "required": ["filename", "content"],
            "additionalProperties": False
        }
    },
    {
        "type": "function",
        "name": "read_note",
        "description": "Lee el contenido de una nota existente dentro de la carpeta de trabajo de Luna.",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {
                    "type": "string",
                    "description": "Nombre del archivo dentro del workspace."
                }
            },
            "required": ["filename"],
            "additionalProperties": False
        }
    },
    {
        "type": "function",
        "name": "list_notes",
        "description": "Lista los archivos disponibles en la carpeta de trabajo de Luna.",
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False
        }
    }
]

client = OpenAI(api_key=OPENAI_API_KEY)


def resolve_safe_path(filename: str) -> Path:
    clean_name = filename.lstrip("/\\")
    target = (WORKSPACE_DIR / clean_name).resolve()
    if target != WORKSPACE_DIR and WORKSPACE_DIR not in target.parents:
        raise ValueError("Acceso denegado: ruta fuera del workspace autorizado.")
    return target


def execute_tool(name: str, arguments_json: str) -> str:
    try:
        args = json.loads(arguments_json) if arguments_json else {}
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
            files = [
                str(p.relative_to(WORKSPACE_DIR))
                for p in WORKSPACE_DIR.rglob("*")
                if p.is_file()
            ]
            return json.dumps({"ok": True, "files": files})

        return json.dumps({"ok": False, "error": f"Herramienta desconocida: {name}"})
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)})


async def send_telegram(text: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    for i in range(0, len(text), 4000):
        chunk = text[i : i + 4000]
        async with httpx.AsyncClient(timeout=15.0) as http:
            resp = await http.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": chunk})
            resp.raise_for_status()


async def run_luna_task(prompt: str, reasoning_effort: str = "medium") -> None:
    response = client.responses.create(
        model="gpt-6-luna",
        instructions=SYSTEM_PROMPT,
        input=prompt,
        tools=TOOLS,
        reasoning={"effort": reasoning_effort},
        background=True,
    )
    print(f"[Luna] Tarea iniciada -> id={response.id}")

    while True:
        await asyncio.sleep(2)
        current = client.responses.retrieve(response.id)

        if current.status in ("queued", "in_progress"):
            continue

        if current.status == "failed":
            msg = f"Luna: la tarea ({current.id}) falló."
            print(msg)
            await send_telegram(msg)
            return

        tool_calls = [
            item for item in current.output if getattr(item, "type", None) == "function_call"
        ]

        if tool_calls:
            tool_outputs = []
            for call in tool_calls:
                print(f"[Luna] Ejecutando herramienta: {call.name}({call.arguments})")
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
                instructions=SYSTEM_PROMPT,
                previous_response_id=current.id,
                input=tool_outputs,
                tools=TOOLS,
                reasoning={"effort": reasoning_effort},
                background=True,
            )
            continue

        final_text = current.output_text or "Tarea completada sin mensaje de texto."
        print("[Luna] Tarea completada. Enviando aviso a Telegram...")
        await send_telegram(f"🌙 Luna:\n\n{final_text}")
        return


if __name__ == "__main__":
    encargo = (
        "Crea una nota llamada 'plan_luna.md' con los 3 primeros pasos de mi proyecto "
        "y luego dime qué notas hay en mi carpeta de trabajo."
    )
    asyncio.run(run_luna_task(encargo, reasoning_effort="low"))
