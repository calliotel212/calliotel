"""Watch Mongo for live Calliotel activity and post it to the ops Telegram bot.

The live DIDWW backend can complete buys, SMS, and calls without those route
files being in this GitHub snapshot. This watcher does not change DIDWW code.
It only reads new documents and alerts the admin chat.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

STATE_ID = "telegram_activity_watch"
DEFAULT_POLL_SECS = 12
MAX_BATCH = 80
_INVALID_DB_CHARS = set('/\\. "$*<>:|?\0')
_ENV_FILES = (
    "/var/www/calliotel/backend/.env.local",
    "/var/www/calliotel/backend/.env",
    "/var/www/calliotel/.env",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _doc_id(doc: dict) -> str:
    return _as_text(doc.get("_id") or doc.get("id") or doc.get("order_id") or doc.get("subscription_id") or doc.get("transaction_id"))


def _stamp(doc: dict) -> str:
    for key in (
        "created_at",
        "purchase_date",
        "purchased_at",
        "timestamp",
        "updated_at",
        "started_at",
    ):
        val = doc.get(key)
        if val:
            if isinstance(val, datetime):
                if val.tzinfo is None:
                    val = val.replace(tzinfo=timezone.utc)
                return val.isoformat()
            return str(val)
    return ""


def _email(doc: dict) -> str:
    return _as_text(doc.get("user_email") or doc.get("email") or doc.get("user_id"))


def format_signup(doc: dict) -> str:
    return (
        "👤 NEW SIGNUP\n"
        f"📧 {_email(doc) or 'unknown'}\n"
        f"🆔 {_as_text(doc.get('client_id') or doc.get('_id'))}"
    )


def format_number_buy(doc: dict) -> str:
    phone = _as_text(doc.get("phone_number") or doc.get("number"))
    country = _as_text(doc.get("country") or doc.get("country_code"))
    paid = doc.get("total_paid") or doc.get("price_paid") or doc.get("monthly_cost")
    provider = _as_text(doc.get("provider") or "didww")
    paid_s = f"${float(paid):.2f}" if paid not in (None, "") else "?"
    return (
        "📱 NEW NUMBER PURCHASED\n"
        f"Number: {phone or '?'}\n"
        f"Country: {country or '?'}\n"
        f"User: {_email(doc) or '?'}\n"
        f"Paid: {paid_s}\n"
        f"Provider: {provider}"
    )


def format_sms(doc: dict) -> str:
    direction = _as_text(doc.get("direction") or "sms").lower() or "sms"
    inbound = direction == "inbound"
    title = "📩 INBOUND SMS" if inbound else "📤 OUTBOUND SMS"
    frm = _as_text(doc.get("from_number") or doc.get("from") or doc.get("src"))
    to = _as_text(doc.get("to_number") or doc.get("to") or doc.get("dst") or doc.get("phone_number"))
    # Never forward SMS bodies or OTP codes to Telegram.
    return (
        f"{title}\n"
        f"From: {frm or '?'}\n"
        f"To: {to or '?'}\n"
        f"User: {_email(doc) or '?'}"
    )


def format_call(doc: dict) -> str:
    direction = _as_text(doc.get("direction") or "call").lower() or "call"
    title = "📞 INBOUND CALL" if direction == "inbound" else "📞 OUTBOUND CALL"
    frm = _as_text(doc.get("from_number") or doc.get("from"))
    to = _as_text(doc.get("to_number") or doc.get("to"))
    status = _as_text(doc.get("status") or "started")
    duration = doc.get("duration")
    cost = doc.get("cost")
    extra = f"Status: {status}"
    if duration not in (None, ""):
        extra += f" | Duration: {duration}s"
    if cost not in (None, ""):
        try:
            extra += f" | Cost: ${float(cost):.4f}"
        except Exception:
            extra += f" | Cost: {cost}"
    return (
        f"{title}\n"
        f"From: {frm or '?'}\n"
        f"To: {to or '?'}\n"
        f"User: {_email(doc) or '?'}\n"
        f"{extra}"
    )


def format_payment(doc: dict) -> str:
    amount = doc.get("amount") or doc.get("credits") or doc.get("amount_usd")
    try:
        amount_s = f"${float(amount):.2f}"
    except Exception:
        amount_s = _as_text(amount) or "?"
    kind = _as_text(doc.get("type") or doc.get("kind") or doc.get("provider") or "payment")
    return (
        "💰 PAYMENT / WALLET\n"
        f"User: {_email(doc) or '?'}\n"
        f"Amount: {amount_s}\n"
        f"Type: {kind}"
    )


def format_otp(doc: dict) -> str:
    phone = _as_text(doc.get("phone_number") or doc.get("phone"))
    service = _as_text(doc.get("service_name") or doc.get("service"))
    paid = doc.get("price_paid") or doc.get("price")
    try:
        paid_s = f"${float(paid):.2f}"
    except Exception:
        paid_s = "?"
    status = _as_text(doc.get("status") or "waiting")
    # Status only — never include sms_code / sms_text.
    return (
        "🔢 OTP ORDER\n"
        f"Number: {phone or '?'}\n"
        f"Service: {service or '?'}\n"
        f"User: {_email(doc) or '?'}\n"
        f"Paid: {paid_s}\n"
        f"Status: {status}"
    )


STREAMS: list[dict[str, Any]] = [
    {"name": "users", "collection": "users", "format": format_signup},
    {"name": "user_numbers", "collection": "user_numbers", "format": format_number_buy},
    {"name": "purchased_numbers", "collection": "purchased_numbers", "format": format_number_buy},
    {"name": "sms_messages", "collection": "sms_messages", "format": format_sms},
    {"name": "voice_calls", "collection": "voice_calls", "format": format_call},
    {"name": "wallet_transactions", "collection": "wallet_transactions", "format": format_payment},
    {"name": "otp_orders", "collection": "otp_orders", "format": format_otp},
    {"name": "fivesim_otp_orders", "collection": "fivesim_otp_orders", "format": format_otp},
]


async def _load_state(db) -> dict:
    doc = await db.telegram_activity_state.find_one({"_id": STATE_ID})
    return doc or {"_id": STATE_ID, "seen": {}, "primed": False}


async def _save_state(db, state: dict) -> None:
    state = dict(state)
    state["_id"] = STATE_ID
    state["updated_at"] = _now_iso()
    existing = await db.telegram_activity_state.find_one({"_id": STATE_ID})
    if existing:
        await db.telegram_activity_state.update_one({"_id": STATE_ID}, {"$set": state})
    else:
        await db.telegram_activity_state.insert_one(state)


async def _collection_exists(db, name: str) -> bool:
    try:
        await db[name].find_one({})
        return True
    except Exception:
        return False


async def _recent_docs(db, collection: str, seen_ids: set[str]) -> list[dict]:
    coll = db[collection]
    docs: list[dict] = []
    try:
        cursor = coll.find({}).sort("created_at", -1).limit(MAX_BATCH)
        docs = await cursor.to_list(MAX_BATCH)
    except Exception:
        try:
            cursor = coll.find({})
            docs = await cursor.to_list(MAX_BATCH)
        except Exception as e:
            logger.warning("activity watch could not read %s: %s", collection, e)
            return []
    fresh = []
    for doc in docs:
        did = _doc_id(doc)
        if not did or did in seen_ids:
            continue
        fresh.append(doc)
    fresh.reverse()
    return fresh


async def poll_once(db, send: Callable, *, prime_only: bool = False) -> dict:
    """Scan watched collections once. Returns counts of alerts sent."""
    state = await _load_state(db)
    seen: dict[str, list[str]] = dict(state.get("seen") or {})
    primed = bool(state.get("primed"))
    sent = 0
    scanned = 0

    for stream in STREAMS:
        name = stream["name"]
        known = set(seen.get(name) or [])
        docs = await _recent_docs(db, stream["collection"], known)
        scanned += len(docs)
        new_ids = list(known)
        for doc in docs:
            did = _doc_id(doc)
            new_ids.append(did)
            if prime_only or not primed:
                continue
            text = stream["format"](doc)
            try:
                result = send(text)
                if asyncio.iscoroutine(result):
                    await result
                sent += 1
            except Exception as e:
                logger.warning("activity alert failed for %s %s: %s", name, did, e)
        # Keep the newest ids only so the state doc stays small.
        seen[name] = new_ids[-400:]

    state["seen"] = seen
    state["primed"] = True
    await _save_state(db, state)
    return {"sent": sent, "scanned": scanned, "primed": primed}


async def watch_forever(db, send: Callable, poll_secs: int = DEFAULT_POLL_SECS) -> None:
    # First pass only records current ids so Telegram is not flooded with history.
    await poll_once(db, send, prime_only=True)
    logger.info("telegram activity watch primed; polling every %ss", poll_secs)
    while True:
        try:
            result = await poll_once(db, send)
            if result["sent"]:
                logger.info("telegram activity watch sent %s alert(s)", result["sent"])
        except Exception as e:
            logger.warning("telegram activity watch loop error: %s", e)
        await asyncio.sleep(max(5, int(poll_secs)))


def poll_seconds() -> int:
    try:
        return max(5, int(os.environ.get("TELEGRAM_ACTIVITY_POLL_SECS") or DEFAULT_POLL_SECS))
    except Exception:
        return DEFAULT_POLL_SECS


def _clean_env(value: str | None) -> str:
    return (value or "").strip().strip('"').strip("'")


def valid_mongo_db_name(name: str | None) -> bool:
    text = _clean_env(name)
    return bool(text) and not any(ch in text for ch in _INVALID_DB_CHARS)


def mongo_db_name_from_url(url: str | None) -> str:
    raw = _clean_env(url)
    if not raw:
        return ""
    parsed = urlparse(raw)
    path = (parsed.path or "").lstrip("/")
    return path.split("/")[0].split("?")[0].strip()


def load_watch_env() -> None:
    """Load production .env files, overriding systemd's unexpanded values."""
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for path in _ENV_FILES:
        if os.path.isfile(path):
            load_dotenv(path, override=True)


def resolve_mongo_settings() -> tuple[str, str]:
    """Return (mongo_url, db_name). Never use a DB name containing '$'."""
    url = _clean_env(
        os.environ.get("MONGO_URL")
        or os.environ.get("MONGODB_URI")
        or os.environ.get("DATABASE_URL")
    )
    for key in ("DB_NAME", "MONGO_DB", "DATABASE_NAME", "MONGO_DATABASE"):
        candidate = _clean_env(os.environ.get(key))
        if valid_mongo_db_name(candidate):
            if not url:
                raise RuntimeError("MONGO_URL is missing")
            return url, candidate
    from_url = mongo_db_name_from_url(url)
    if valid_mongo_db_name(from_url):
        return url, from_url
    raise RuntimeError("Mongo database name is missing or invalid")
