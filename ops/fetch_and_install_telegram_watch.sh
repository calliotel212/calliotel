#!/bin/bash
# Download and install the Telegram activity watcher on the live server.
# Safe: does not replace DIDWW routes and does not restart calliotel-api.
#
# Dry run:
#   curl -fsSL <this-script-url> | bash
# Apply:
#   curl -fsSL <this-script-url> | bash -s -- --apply
set -euo pipefail

umask 077

BRANCH="${CALLIOTEL_WATCH_BRANCH:-cursor/telegram-activity-alerts-f7f0}"
BASE="https://raw.githubusercontent.com/calliotel212/calliotel/${BRANCH}"
APPLY_FLAG="${1:-}"

DEST="$(mktemp -d /tmp/calliotel-telegram-watch.XXXXXX)"
chmod 700 "$DEST"
cleanup() { rm -rf "$DEST"; }
trap cleanup EXIT

mkdir -p "$DEST/_server_backend/services" "$DEST/_server_backend/scripts" "$DEST/ops"

curl -fsSL "$BASE/_server_backend/services/telegram_admin_alerts.py" \
  -o "$DEST/_server_backend/services/telegram_admin_alerts.py"
curl -fsSL "$BASE/_server_backend/services/telegram_activity_watch.py" \
  -o "$DEST/_server_backend/services/telegram_activity_watch.py"
curl -fsSL "$BASE/_server_backend/scripts/telegram_activity_watch.py" \
  -o "$DEST/_server_backend/scripts/telegram_activity_watch.py"
curl -fsSL "$BASE/ops/install_telegram_activity_watch.py" \
  -o "$DEST/ops/install_telegram_activity_watch.py"

# Refuse anything that is not a regular downloaded file.
for f in \
  "$DEST/_server_backend/services/telegram_admin_alerts.py" \
  "$DEST/_server_backend/services/telegram_activity_watch.py" \
  "$DEST/_server_backend/scripts/telegram_activity_watch.py" \
  "$DEST/ops/install_telegram_activity_watch.py"
do
  if [[ ! -f "$f" || -L "$f" ]]; then
    echo "FAIL  download is missing or not a regular file: $f" >&2
    exit 1
  fi
done

export CALLIOTEL_BACKEND="${CALLIOTEL_BACKEND:-/var/www/calliotel/backend}"
/var/www/calliotel/venv/bin/python "$DEST/ops/install_telegram_activity_watch.py" $APPLY_FLAG
