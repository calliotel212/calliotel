#!/usr/bin/env python3
"""Run the Telegram activity watcher on the production server.

  /var/www/calliotel/venv/bin/python scripts/telegram_activity_watch.py
  /var/www/calliotel/venv/bin/python scripts/telegram_activity_watch.py --check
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

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("telegram_activity_watch")


async def _connect_db():
    from motor.motor_asyncio import AsyncIOMotorClient
    from services.telegram_activity_watch import load_watch_env, resolve_mongo_settings

    load_watch_env()
    mongo_url, db_name = resolve_mongo_settings()
    client = AsyncIOMotorClient(
        mongo_url,
        serverSelectionTimeoutMS=8000,
        connectTimeoutMS=10000,
        socketTimeoutMS=10000,
    )
    db = client[db_name]
    await db.command("ping")
    logger.info("telegram activity watch connected to mongo db=%s", db_name)
    return db


async def _main() -> int:
    from services.telegram_admin_alerts import configured, notify_admins
    from services.telegram_activity_watch import poll_seconds, watch_forever

    check_only = "--check" in sys.argv
    db = await _connect_db()

    if not configured():
        logger.error("TELEGRAM_BOT_TOKEN / TELEGRAM_ADMIN_CHAT_IDS missing — watcher cannot send")
        return 2

    if check_only:
        logger.info("telegram activity watch check ok")
        return 0

    await notify_admins(
        "✅ Calliotel activity watch is ON\n"
        "You will now get Telegram alerts for signup, number buy, SMS, call, OTP, and payment.",
        also_email=False,
    )
    await watch_forever(db, lambda text: notify_admins(text, also_email=False), poll_secs=poll_seconds())
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
