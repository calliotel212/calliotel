"""Tests for Telegram activity formatting and the Mongo watcher."""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from local_memory_db import MemoryDB
from services.telegram_activity_watch import (
    format_call,
    format_number_buy,
    format_otp,
    format_sms,
    mongo_db_name_from_url,
    poll_once,
    resolve_mongo_settings,
    valid_mongo_db_name,
)
from services import telegram_admin_alerts as alerts


class _Chain:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, field, direction=-1):
        self.rows.sort(key=lambda d: d.get(field) or "", reverse=direction < 0)
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def to_list(self, n=None):
        return list(self.rows if n is None else self.rows[:n])


class MotorishCollection:
    def __init__(self, inner):
        self.inner = inner

    async def find_one(self, query, projection=None):
        return await self.inner.find_one(query, projection)

    async def insert_one(self, doc):
        return await self.inner.insert_one(doc)

    async def update_one(self, query, update):
        return await self.inner.update_one(query, update)

    def find(self, query=None, projection=None):
        rows = [dict(d) for d in self.inner.docs if True]
        if query:
            rows = [d for d in self.inner.docs if all(d.get(k) == v for k, v in query.items())]
        return _Chain(rows)


class MotorishDB:
    def __init__(self):
        self._mem = MemoryDB()

    def __getattr__(self, name):
        return MotorishCollection(getattr(self._mem, name))

    def __getitem__(self, name):
        return MotorishCollection(getattr(self._mem, name))


def test_formatters_include_buy_sms_call_details():
    buy = format_number_buy({
        "phone_number": "+13375550100",
        "country": "US",
        "user_email": "a@b.com",
        "total_paid": 2.16,
        "provider": "didww",
    })
    assert "NEW NUMBER PURCHASED" in buy
    assert "+13375550100" in buy
    assert "didww" in buy

    sms = format_sms({
        "direction": "inbound",
        "from_number": "+15551111",
        "to_number": "+13375550100",
        "text": "Your code is 123456",
        "user_email": "a@b.com",
    })
    assert "INBOUND SMS" in sms
    assert "+15551111" in sms
    assert "123456" not in sms
    assert "Your code" not in sms

    call = format_call({
        "direction": "outbound",
        "from_number": "+13375550100",
        "to_number": "+15552222",
        "status": "completed",
        "duration": 42,
        "cost": 0.08,
        "user_email": "a@b.com",
    })
    assert "OUTBOUND CALL" in call
    assert "42s" in call

    otp = format_otp({
        "phone_number": "+13375550100",
        "service_name": "WhatsApp",
        "price_paid": 1.2,
        "status": "got_sms",
        "sms_code": "654321",
        "sms_text": "Your WhatsApp code is 654321",
        "user_email": "a@b.com",
    })
    assert "OTP ORDER" in otp
    assert "got_sms" in otp
    assert "654321" not in otp
    assert "WhatsApp code" not in otp


def test_first_poll_primes_without_flooding_then_alerts_new_activity():
    async def _run():
        db = MotorishDB()
        await db.user_numbers.insert_one({
            "_id": "old-buy",
            "phone_number": "+1000",
            "created_at": "2026-01-01T00:00:00+00:00",
            "user_email": "old@x.com",
        })

        sent = []

        async def send(text):
            sent.append(text)

        first = await poll_once(db, send, prime_only=True)
        assert first["sent"] == 0
        assert sent == []

        await db.sms_messages.insert_one({
            "_id": "sms-1",
            "direction": "inbound",
            "from_number": "+1555",
            "to_number": "+1000",
            "text": "hello",
            "created_at": "2026-12-23T16:00:00+00:00",
            "user_email": "new@x.com",
        })
        await db.voice_calls.insert_one({
            "_id": "call-1",
            "direction": "inbound",
            "from_number": "+1555",
            "to_number": "+1000",
            "status": "completed",
            "created_at": "2026-12-23T16:01:00+00:00",
            "user_email": "new@x.com",
        })
        await db.user_numbers.insert_one({
            "_id": "buy-2",
            "phone_number": "+2000",
            "country": "US",
            "total_paid": 2.16,
            "provider": "didww",
            "created_at": "2026-12-23T16:02:00+00:00",
            "user_email": "new@x.com",
        })

        second = await poll_once(db, send)
        assert second["sent"] == 3
        blob = "\n".join(sent)
        assert "INBOUND SMS" in blob
        assert "INBOUND CALL" in blob
        assert "NEW NUMBER PURCHASED" in blob

        third = await poll_once(db, send)
        assert third["sent"] == 0

    asyncio.run(_run())


def test_alert_helper_reads_admin_chat_ids(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_IDS", "111, 222;333")
    assert alerts.configured() is True
    assert alerts.admin_chat_ids() == ["111", "222", "333"]


def test_mongo_db_name_rejects_dollar_and_falls_back_to_url(monkeypatch):
    monkeypatch.setenv("MONGO_URL", "mongodb+srv://user:p$ass@cluster.mongodb.net/calliotel?retryWrites=true")
    monkeypatch.setenv("DB_NAME", "$DB_NAME")
    assert valid_mongo_db_name("$DB_NAME") is False
    assert mongo_db_name_from_url(os.environ["MONGO_URL"]) == "calliotel"
    url, name = resolve_mongo_settings()
    assert name == "calliotel"
    assert "p$ass" in url


def test_mongo_db_name_keeps_plain_db_name(monkeypatch):
    monkeypatch.setenv("MONGO_URL", "mongodb://localhost:27017")
    monkeypatch.setenv("DB_NAME", "calliotel")
    url, name = resolve_mongo_settings()
    assert url == "mongodb://localhost:27017"
    assert name == "calliotel"
