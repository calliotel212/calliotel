"""Look up a customer's number(s): provider, country, status, and how it was bought.

Reuses the app's own DB connection, so run it on the server. Helps answer
"where did this number come from / is it SMS-capable" for a support ticket.

Usage (on the server):
  /var/www/calliotel/venv/bin/python scripts/lookup_number.py <email-or-phone>
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Telnyx SMS-capable countries (from telnyx_routes.py). Everything else = no OTP.
SMS_COUNTRIES = {"US", "CA", "PR", "GB", "NL", "SE", "DO", "JM", "IE", "GR", "HU", "NZ", "LV", "EE"}


def _phone_variants(term: str) -> list[str]:
    digits = re.sub(r"\D", "", term or "")
    out = {term}
    if digits:
        out |= {digits, "+" + digits}
    return [v for v in out if v]


async def _run(term: str) -> int:
    from database import db

    phones = _phone_variants(term)
    query = {"$or": [{"user_email": term}, {"user_id": term}, {"_id": term}]
             + [{"phone_number": p} for p in phones]}

    found = []
    for coll in ("user_numbers", "purchased_numbers"):
        try:
            rows = await getattr(db, coll).find(query).to_list(length=50)
        except Exception as e:
            print(f"(could not query {coll}: {e})")
            rows = []
        for r in rows:
            r["_collection"] = coll
            found.append(r)

    if not found:
        print(f"No numbers found for: {term}")
        return 1

    for r in found:
        country = str(r.get("country") or r.get("country_code") or "").upper()
        sms_ok = country in SMS_COUNTRIES if country else None
        print("=" * 48)
        print(f"  collection : {r.get('_collection')}")
        print(f"  phone      : {r.get('phone_number') or r.get('_id')}")
        print(f"  country    : {country or 'unknown'}")
        print(f"  provider   : {r.get('provider') or r.get('source') or 'unknown'}")
        print(f"  status     : {r.get('status')}")
        print(f"  created_at : {r.get('created_at') or r.get('purchased_at')}")
        print(f"  price_paid : {r.get('price_paid') or r.get('total_paid') or r.get('monthly_cost')}")
        print(f"  number_id  : {r.get('number_id') or r.get('provider_id')}")
        if sms_ok is True:
            print("  SMS/OTP    : ✅ country supports inbound SMS")
        elif sms_ok is False:
            print("  SMS/OTP    : ❌ NO inbound SMS for this country — cannot receive OTP")
        print("  raw        : " + json.dumps({k: str(v) for k, v in r.items()}, default=str))
    print("=" * 48)
    return 0


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print("Usage: python scripts/lookup_number.py <email-or-phone>")
        return 2
    return asyncio.run(_run(args[0]))


if __name__ == "__main__":
    sys.exit(main())
