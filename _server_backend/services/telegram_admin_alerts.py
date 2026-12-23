"""Ops Telegram alerts for signup, purchase, SMS, call, and payment events.

Uses TELEGRAM_BOT_TOKEN + TELEGRAM_ADMIN_CHAT_IDS only.
Never touches SUPPORT_TELEGRAM_* (that is the tickets bot).
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

_THROTTLE: dict[str, float] = {}


def bot_token() -> str:
    return (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()


def admin_chat_ids() -> list[str]:
    raw = (os.environ.get("TELEGRAM_ADMIN_CHAT_IDS") or "").replace(";", ",")
    return [x.strip() for x in raw.split(",") if x.strip()]


def configured() -> bool:
    return bool(bot_token() and admin_chat_ids())


async def _send_one(chat_id: str, text: str) -> bool:
    token = bot_token()
    if not token:
        return False
    payload = {
        "chat_id": chat_id,
        "text": text[:3900],
        "disable_web_page_preview": True,
    }
    try:
        async with httpx.AsyncClient(timeout=15) as cx:
            r = await cx.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json=payload,
            )
            data = r.json() if r.content else {}
            if r.status_code != 200 or not data.get("ok"):
                logger.warning(
                    "ops telegram send failed chat=%s status=%s body=%s",
                    chat_id,
                    r.status_code,
                    (r.text or "")[:200],
                )
                return False
            return True
    except Exception as e:
        logger.warning("ops telegram send error chat=%s: %s", chat_id, e)
        return False


async def notify_admins(
    text: str,
    *,
    also_email: bool = True,
    email_subject: Optional[str] = None,
) -> bool:
    """Send an ops alert to every admin chat. Never raises."""
    if not configured():
        logger.warning("ops telegram not configured (TELEGRAM_BOT_TOKEN / TELEGRAM_ADMIN_CHAT_IDS)")
        return False
    ok_any = False
    for chat_id in admin_chat_ids():
        if await _send_one(chat_id, text):
            ok_any = True
    if also_email:
        try:
            from services.resend_service import send_email

            subject = email_subject or "Calliotel alert"
            html = f"<pre>{text}</pre>"
            for addr in (
                os.environ.get("ADMIN_ALERT_EMAIL") or "",
                "bigboss@calliotel.com",
            ):
                addr = addr.strip()
                if addr:
                    try:
                        await send_email(addr, subject, html)
                    except Exception as e:
                        logger.warning("ops email alert failed for %s: %s", addr, e)
                    break
        except Exception:
            pass
    return ok_any


def alert(text: str) -> None:
    """Fire-and-forget helper used by payment routes (sync call sites)."""
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(notify_admins(text, also_email=False))
    except RuntimeError:
        try:
            asyncio.run(notify_admins(text, also_email=False))
        except Exception as e:
            logger.warning("ops telegram alert() failed: %s", e)
    except Exception as e:
        logger.warning("ops telegram alert() failed: %s", e)


def alert_throttled(key: str, text: str, cooldown_secs: int = 300) -> None:
    now = time.time()
    last = _THROTTLE.get(key, 0.0)
    if now - last < max(1, int(cooldown_secs)):
        return
    _THROTTLE[key] = now
    alert(text)
