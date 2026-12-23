#!/usr/bin/env python3
"""Install the Telegram activity watcher on the live Calliotel server.

This does NOT replace DIDWW routes and does NOT restart calliotel-api.
It only:
  • copies the watcher + alert helper into the live backend,
  • installs a systemd service,
  • sends one test message to the ops Telegram chat.

Dry run by default. Pass --apply to write.

  /var/www/calliotel/venv/bin/python /tmp/install_telegram_activity_watch.py
  /var/www/calliotel/venv/bin/python /tmp/install_telegram_activity_watch.py --apply
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

APPLY = "--apply" in sys.argv
BACKEND = Path(os.environ.get("CALLIOTEL_BACKEND", "/var/www/calliotel/backend"))
SRC_ROOT = Path(__file__).resolve().parents[1] / "_server_backend"
UNIT_PATH = Path("/etc/systemd/system/calliotel-telegram-watch.service")

FILES = [
    ("services/telegram_admin_alerts.py", False),  # copy only if missing
    ("services/telegram_activity_watch.py", True),
    ("scripts/telegram_activity_watch.py", True),
]

UNIT = """[Unit]
Description=Calliotel Telegram activity watch
After=network.target

[Service]
Type=simple
WorkingDirectory=/var/www/calliotel/backend
EnvironmentFile=-/var/www/calliotel/.env
EnvironmentFile=-/var/www/calliotel/backend/.env
ExecStart=/var/www/calliotel/venv/bin/python /var/www/calliotel/backend/scripts/telegram_activity_watch.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
"""


def _src(rel: str) -> Path:
    here = Path(__file__).resolve().parent
    candidates = [
        SRC_ROOT / rel,
        here / rel,
        here.parent / rel,
        Path("/tmp/calliotel-telegram-watch") / rel,
    ]
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError(rel)


def main() -> int:
    print("=== Calliotel Telegram activity watch installer ===")
    print(f"backend: {BACKEND}")
    print(f"mode: {'APPLY' if APPLY else 'DRY RUN'}")

    if not BACKEND.exists():
        print(f"FAIL  backend folder not found: {BACKEND}")
        return 2

    planned = []
    for rel, overwrite in FILES:
        dest = BACKEND / rel
        src = _src(rel)
        if dest.exists() and not overwrite:
            print(f"KEEP  {dest} (already present — not overwritten)")
            continue
        action = "UPDATE" if dest.exists() else "COPY"
        print(f"{action}  {src} -> {dest}")
        planned.append((src, dest))

    print(f"UNIT  {UNIT_PATH}")
    if not APPLY:
        print("\nDry run only. Re-run with --apply to install.")
        return 0

    for src, dest in planned:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        print(f"wrote {dest}")

    UNIT_PATH.write_text(UNIT)
    subprocess.check_call(["systemctl", "daemon-reload"])
    subprocess.check_call(["systemctl", "enable", "--now", "calliotel-telegram-watch.service"])
    subprocess.check_call(["systemctl", "restart", "calliotel-telegram-watch.service"])
    status = subprocess.check_output(
        ["systemctl", "is-active", "calliotel-telegram-watch.service"],
        text=True,
    ).strip()
    print(f"service: {status}")
    if status != "active":
        print("FAIL  watcher service is not active")
        return 1
    print("OK    watcher installed. Check Telegram for the ON message.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
