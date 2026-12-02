import json
import os
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ALLOWED_CHAT_ID = int(os.environ["TELEGRAM_CHAT_ID"])

WORKSPACE_DIR = (Path.home() / "luna" / "workspace").resolve()
LISTS_DIR = WORKSPACE_DIR / "listas"
LISTS_DIR.mkdir(parents=True, exist_ok=True)

CONFIG_PATH = WORKSPACE_DIR / "config.json"
DEFAULT_DIGEST_TIME = "08:30"

client = OpenAI(api_key=OPENAI_API_KEY)


def resolve_safe_path(filename: str) -> Path:
    clean_name = filename.lstrip("/\\")
    target = (WORKSPACE_DIR / clean_name).resolve()
    if target != WORKSPACE_DIR and WORKSPACE_DIR not in target.parents:
        raise ValueError("Acceso denegado: ruta fuera del workspace autorizado.")
    return target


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