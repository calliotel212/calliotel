#!/usr/bin/env python3
"""Run the Telegram activity watcher on the production server.

  /var/www/calliotel/venv/bin/python scripts/telegram_activity_watch.py
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv("/var/www/calliotel/.env")
load_dotenv(ROOT / ".env")
load_dotenv(ROOT / ".env.local")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("telegram_activity_watch")


async def _main() -> int:
    from database import db
    from services.telegram_admin_alerts import configured, notify_admins
    from services.telegram_activity_watch import poll_seconds, watch_forever

    if not configured():
        logger.error("TELEGRAM_BOT_TOKEN / TELEGRAM_ADMIN_CHAT_IDS missing — watcher cannot send")
        return 2

    await notify_admins(
        "✅ Calliotel activity watch is ON\n"
        "You will now get Telegram alerts for signup, number buy, SMS, call, OTP, and payment.",
        also_email=False,
    )
    await watch_forever(db, lambda text: notify_admins(text, also_email=False), poll_secs=poll_seconds())
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
