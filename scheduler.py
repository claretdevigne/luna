import asyncio
from datetime import datetime
import json

from config import ALLOWED_CHAT_ID, LISTS_DIR, load_config, save_config
from telegram_io import send_telegram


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


async def reminder_loop() -> None:
    while True:
        try:
            now = datetime.now()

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