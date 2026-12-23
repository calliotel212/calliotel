#!/bin/bash
# Download and install the Telegram activity watcher on the live server.
# Safe: does not replace DIDWW routes and does not restart calliotel-api.
#
# Dry run:
#   bash /tmp/fetch_and_install_telegram_watch.sh
# Apply:
#   bash /tmp/fetch_and_install_telegram_watch.sh --apply
set -euo pipefail

BRANCH="${CALLIOTEL_WATCH_BRANCH:-cursor/telegram-activity-alerts-f7f0}"
BASE="https://raw.githubusercontent.com/calliotel212/calliotel/${BRANCH}"
DEST="/tmp/calliotel-telegram-watch"
APPLY_FLAG="${1:-}"

mkdir -p "$DEST/services" "$DEST/scripts" "$DEST/ops"

curl -fsSL "$BASE/_server_backend/services/telegram_admin_alerts.py" -o "$DEST/services/telegram_admin_alerts.py"
curl -fsSL "$BASE/_server_backend/services/telegram_activity_watch.py" -o "$DEST/services/telegram_activity_watch.py"
curl -fsSL "$BASE/_server_backend/scripts/telegram_activity_watch.py" -o "$DEST/scripts/telegram_activity_watch.py"
curl -fsSL "$BASE/ops/install_telegram_activity_watch.py" -o "$DEST/ops/install_telegram_activity_watch.py"

# Let the installer find the downloaded files.
export CALLIOTEL_BACKEND="${CALLIOTEL_BACKEND:-/var/www/calliotel/backend}"
cd "$DEST"
/var/www/calliotel/venv/bin/python "$DEST/ops/install_telegram_activity_watch.py" $APPLY_FLAG
