import asyncio

from scheduler import reminder_loop
from telegram_io import poll_telegram


async def main() -> None:
    await asyncio.gather(poll_telegram(), reminder_loop())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[Luna] Detenida por el usuario.")