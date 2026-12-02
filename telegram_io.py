import asyncio
import traceback
import httpx

from agent_runner import run_luna_task
from config import ALLOWED_CHAT_ID, TELEGRAM_BOT_TOKEN, client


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
                print(f"[Error polling] {type(exc).__name__}: {exc!r}")
                traceback.print_exc()
                await asyncio.sleep(5)