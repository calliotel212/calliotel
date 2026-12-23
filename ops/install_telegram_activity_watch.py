#!/usr/bin/env python3
"""Install the Telegram activity watcher on the live Calliotel server.

This does NOT replace DIDWW routes and does NOT restart calliotel-api.
It only:
  • copies the watcher + alert helper into the live backend,
  • installs a systemd service,
  • sends one test message to the ops Telegram chat.

Dry run by default. Pass --apply to write.

  /var/www/calliotel/venv/bin/python ops/install_telegram_activity_watch.py
  /var/www/calliotel/venv/bin/python ops/install_telegram_activity_watch.py --apply
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

APPLY = "--apply" in sys.argv
BACKEND = Path(os.environ.get("CALLIOTEL_BACKEND", "/var/www/calliotel/backend"))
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
ExecStart=/var/www/calliotel/venv/bin/python /var/www/calliotel/backend/scripts/telegram_activity_watch.py
Restart=always
RestartSec=5
PrivateTmp=true
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
"""


def _is_regular_file(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink()
    except OSError:
        return False


def _src(rel: str) -> Path:
    """Resolve a source file next to this installer. Never search /tmp."""
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent / "_server_backend" / rel,  # git checkout
        here.parent / rel,  # fetch layout: DEST/services and DEST/scripts
    ]
    for path in candidates:
        if _is_regular_file(path):
            return path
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
            existing = dest.read_text(errors="replace") if dest.is_file() else ""
            if "def notify_admins" in existing and "def configured" in existing:
                print(f"KEEP  {dest} (already present — not overwritten)")
                continue
            print(f"UPDATE  {src} -> {dest} (existing helper cannot send watcher alerts)")
            planned.append((src, dest))
            continue
        action = "UPDATE" if dest.exists() else "COPY"
        print(f"{action}  {src} -> {dest}")
        planned.append((src, dest))

    print(f"UNIT  {UNIT_PATH}")
    if not APPLY:
        print("\nDry run only. Re-run with --apply to install.")
        return 0

    for src, dest in planned:
        if not _is_regular_file(src):
            print(f"FAIL  refusing to copy non-regular source: {src}")
            return 1
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest, follow_symlinks=False)
        print(f"wrote {dest}")

    check = subprocess.run(
        [
            "/var/www/calliotel/venv/bin/python",
            str(BACKEND / "scripts" / "telegram_activity_watch.py"),
            "--check",
        ],
        cwd=str(BACKEND),
        check=False,
    )
    if check.returncode != 0:
        print("FAIL  watcher could not connect to Mongo or Telegram config")
        return 1

    UNIT_PATH.write_text(UNIT)
    subprocess.check_call(["systemctl", "daemon-reload"])
    subprocess.check_call(["systemctl", "enable", "--now", "calliotel-telegram-watch.service"])
    subprocess.check_call(["systemctl", "restart", "calliotel-telegram-watch.service"])
    time.sleep(4)
    status = subprocess.check_output(
        ["systemctl", "is-active", "calliotel-telegram-watch.service"],
        text=True,
    ).strip()
    print(f"service: {status}")
    if status != "active":
        print("FAIL  watcher service is not active")
        subprocess.run(
            ["journalctl", "-u", "calliotel-telegram-watch.service", "-n", "30", "--no-pager"],
            check=False,
        )
        return 1
    print("OK    watcher installed. Check Telegram for the ON message.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
