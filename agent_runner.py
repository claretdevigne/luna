import asyncio
from datetime import datetime
import json

from config import WORKSPACE_DIR, client
import dev_ops
import storage
from tool_loader import DRAFTS_DIR, approve_draft_tool, load_custom_tools, reject_draft_tool

BASE_TOOLS = [
    {
        "type": "function",
        "name": "propose_file",
        "description": (
            "Guarda un borrador de código o archivo para ~/luna/workspace y lo deja pendiente de aprobación del usuario. "
            "Usa esto cuando estés programando, creando o modificando archivos y el usuario deba aprobar antes de guardar."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "Ruta relativa en ~/luna/workspace, ej. 'scripts/calc.py'."},
                "content": {"type": "string", "description": "Contenido completo propuesto para el archivo."},
                "summary": {"type": "string", "description": "Breve resumen del avance o cambio propuesto."},
            },
            "required": ["filename", "content", "summary"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "approve_file",
        "description": "Aprueba y guarda un borrador de archivo pendiente en su ruta definitiva dentro de ~/luna/workspace.",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "Ruta relativa del borrador a aprobar."}
            },
            "required": ["filename"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "reject_file",
        "description": "Rechaza y descarta un borrador de archivo pendiente.",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "Ruta relativa del borrador a rechazar."}
            },
            "required": ["filename"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "run_command",
        "description": (
            "Ejecuta un comando en terminal con directorio de trabajo ~/luna/workspace y devuelve returncode, stdout y stderr. "
            "Si el comando es sensible o toca rutas fuera del workspace, pide aprobación previa al usuario antes de pasar confirm=true."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Comando de shell a ejecutar en ~/luna/workspace."},
                "timeout_sec": {
                    "type": "integer",
                    "description": "Tiempo máximo de espera en segundos (1 a 120, por defecto 20).",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Pon en true solo si el usuario ya aprobó explícitamente un comando sensible.",
                },
            },
            "required": ["command", "timeout_sec", "confirm"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "propose_tool",
        "description": (
            "Guarda el código de una nueva herramienta en tool_drafts para revisión del usuario. "
            "El archivo debe definir TOOL_SPEC (dict con name, description, parameters) y run(args: dict) -> dict."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "tool_name": {"type": "string", "description": "Nombre en snake_case, ej. 'system_uptime'."},
                "python_code": {"type": "string", "description": "Código Python completo de la herramienta."},
            },
            "required": ["tool_name", "python_code"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "approve_tool",
        "description": "Aprueba y activa una herramienta pendiente en tool_drafts moviéndola a custom_tools.",
        "parameters": {
            "type": "object",
            "properties": {
                "tool_name": {"type": "string", "description": "Nombre de la herramienta borrador a aprobar."}
            },
            "required": ["tool_name"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "reject_tool",
        "description": "Rechaza y elimina una herramienta borrador pendiente en tool_drafts.",
        "parameters": {
            "type": "object",
            "properties": {
                "tool_name": {"type": "string", "description": "Nombre de la herramienta borrador a rechazar."}
            },
            "required": ["tool_name"],
            "additionalProperties": False,
        },
    },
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
        "description": "Lee el contenido de una nota o archivo del workspace.",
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


def _propose_tool_draft(tool_name: str, python_code: str) -> dict:
    clean = "".join(c if c.isalnum() or c == "_" else "_" for c in tool_name.strip().lower()).strip("_")
    if not clean:
        raise ValueError("Nombre de herramienta inválido.")
    compile(python_code, f"{clean}.py", "exec")
    draft_path = DRAFTS_DIR / f"{clean}.py"
    draft_path.write_text(python_code, encoding="utf-8")
    return {
        "ok": True,
        "tool_name": clean,
        "draft_path": str(draft_path),
        "code": python_code,
    }


def _list_pending_tool_drafts() -> list[str]:
    if not DRAFTS_DIR.exists():
        return []
    return [p.stem for p in sorted(DRAFTS_DIR.glob("*.py"))]


def build_registry() -> tuple[list[dict], dict]:
    custom_specs, custom_handlers = load_custom_tools()
    handlers = {
        "propose_file": lambda args: dev_ops.propose_file(
            args["filename"], args["content"], args.get("summary", "")
        ),
        "approve_file": lambda args: dev_ops.approve_file(args["filename"]),
        "reject_file": lambda args: dev_ops.reject_file(args["filename"]),
        "run_command": lambda args: dev_ops.run_command(
            args["command"], args.get("timeout_sec", 20), args.get("confirm", False)
        ),
        "propose_tool": lambda args: _propose_tool_draft(args["tool_name"], args["python_code"]),
        "approve_tool": lambda args: approve_draft_tool(args["tool_name"]),
        "reject_tool": lambda args: reject_draft_tool(args["tool_name"]),
        "set_daily_digest": lambda args: storage.set_daily_digest(args.get("time_hhmm")),
        "create_task_list": lambda args: storage.create_task_list(args["list_name"]),
        "add_task": lambda args: storage.add_task(args["list_name"], args["task_text"], args.get("remind_at")),
        "complete_task": lambda args: storage.complete_task(args["list_name"], args["task_id"]),
        "get_task_lists": lambda args: storage.get_task_lists(args.get("list_name")),
        "write_note": lambda args: storage.write_note(args["filename"], args["content"]),
        "read_note": lambda args: storage.read_note(args["filename"]),
        "list_notes": lambda _args: storage.list_notes(),
    }
    for fn_name, fn in custom_handlers.items():
        handlers[fn_name] = fn
    return BASE_TOOLS + custom_specs, handlers


TOOLS, TOOL_HANDLERS = build_registry()


def get_system_prompt() -> str:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    file_drafts = dev_ops.list_file_drafts()
    tool_drafts = _list_pending_tool_drafts()

    drafts_info = (
        f"Borradores de archivos pendientes: {', '.join(file_drafts) if file_drafts else 'ninguno'}.\n"
        f"Borradores de herramientas pendientes: {', '.join(tool_drafts) if tool_drafts else 'ninguno'}."
    )

    return f"""Eres Luna, un agente asistente personal enfocado en ejecutar tareas con precisión, claridad y seguridad.
Fecha y hora local actual del sistema: {now_str}.
{drafts_info}
- Resuelve encargos usando las herramientas disponibles y reporta resultados concretos.
- Nunca inventes datos ni asumas que una acción se realizó si la herramienta devolvió un error.
- Solo puedes leer o crear/editar archivos dentro de tu carpeta de trabajo autorizada ({WORKSPACE_DIR}).
- Cuando programes o modifiques código/archivos, usa `propose_file`, muestra el avance y el código en tu respuesta y pide aprobación explícita antes de llamar a `approve_file`.
- Cuando el usuario pida leer o analizar un fichero, usa `read_note` / `list_notes` y entrega análisis y sugerencias claras sin sobrescribirlo salvo que te pida guardarlo/aprobarlo.
- Cuando ejecutes comandos en terminal con `run_command`, reporta `returncode`, `stdout` y `stderr`. Si devuelve `requires_approval`, muestra el comando y el motivo y pide confirmación antes de reintentarlo con `confirm=true`.
- Cuando necesites crear una nueva herramienta, usa primero `propose_tool`, muestra SIEMPRE el código completo al usuario y pide confirmación antes de llamar a `approve_tool`.
- Si el usuario pide un recordatorio con hora relativa (ej. "en 20 minutos" o "mañana a las 9 am"), calcula la fecha y hora exacta en formato 'YYYY-MM-DD HH:MM' usando la fecha y hora local actual."""


def execute_tool(name: str, arguments_json: str) -> str:
    global TOOLS, TOOL_HANDLERS
    try:
        args = json.loads(arguments_json) if arguments_json else {}
        handler = TOOL_HANDLERS.get(name)
        if not handler:
            return json.dumps({"ok": False, "error": f"Herramienta desconocida: {name}"}, ensure_ascii=False)
        result = handler(args)
        if name in ("approve_tool", "reject_tool"):
            TOOLS, TOOL_HANDLERS = build_registry()
        return json.dumps(result, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


async def run_luna_task(prompt: str, reasoning_effort: str = "low", max_steps: int = 15) -> str:
    try:
        active_tools, _ = build_registry()
        response = client.responses.create(
            model="gpt-6-luna",
            instructions=get_system_prompt(),
            input=prompt,
            tools=active_tools,
            reasoning={"effort": reasoning_effort},
            background=True,
        )

        steps = 0
        while True:
            await asyncio.sleep(2)
            current = client.responses.retrieve(response.id)

            if current.status in ("queued", "in_progress"):
                continue

            if current.status == "failed":
                return f"La tarea ({current.id}) falló en el modelo."

            tool_calls = [item for item in current.output if getattr(item, "type", None) == "function_call"]

            if tool_calls:
                steps += 1
                if steps > max_steps:
                    return "Se alcanzó el límite de pasos de la tarea antes de concluir."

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

                current_tools, _ = build_registry()
                response = client.responses.create(
                    model="gpt-6-luna",
                    instructions=get_system_prompt(),
                    previous_response_id=current.id,
                    input=tool_outputs,
                    tools=current_tools,
                    reasoning={"effort": reasoning_effort},
                    background=True,
                )
                continue

            return current.output_text or "Tarea completada sin mensaje de texto."
    except Exception as exc:
        print(f"[Error run_luna_task] {type(exc).__name__}: {exc!r}")
        return f"Ocurrió un error al ejecutar el encargo: {type(exc).__name__}: {exc}" 
