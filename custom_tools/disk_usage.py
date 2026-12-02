import shutil

TOOL_SPEC = {
    "name": "disk_usage",
    "description": "Consulta el espacio total, usado y libre del sistema de archivos que contiene la ruta indicada (por defecto, /). No modifica archivos.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Ruta del sistema de archivos a consultar; por defecto /.",
                "default": "/"
            }
        },
        "required": []
    }
}

def run(args: dict) -> dict:
    path = args.get("path", "/")
    if not isinstance(path, str) or not path:
        return {"error": "La ruta debe ser una cadena no vacía."}
    try:
        usage = shutil.disk_usage(path)
        gib = 1024 ** 3
        return {
            "path": path,
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "total_gib": round(usage.total / gib, 2),
            "used_gib": round(usage.used / gib, 2),
            "free_gib": round(usage.free / gib, 2)
        }
    except OSError as exc:
        return {"error": f"No se pudo consultar el espacio de {path!r}: {exc}"}
