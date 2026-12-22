#!/usr/bin/env bash
# Validate checked-in Lane A Caddy snippet matches expected port routing.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CADDY_FILE="${CADDY_FILE:-$ROOT/scripts/caddy-lane-a-example.caddy}"

if [[ ! -f "$CADDY_FILE" ]]; then
  echo "Missing Caddyfile snippet: $CADDY_FILE" >&2
  exit 1
fi

body="$(tr -d '[:space:]' <"$CADDY_FILE" | tr '[:upper:]' '[:lower:]')"

assert_contains() {
  local needle="$1"
  local label="$2"
  if [[ "$body" != *"$needle"* ]]; then
    echo "FAIL: expected $label (pattern: $needle)" >&2
    exit 1
  fi
  echo "OK: $label"
}

# Apex: /api/* → 8000
assert_contains 'handle_path/api/*{reverse_proxylocalhost:8000' '/api/* → 8000 (handle_path)'
assert_contains 'handle/advertise*{reverse_proxylocalhost:3000' '/advertise* → 3000'
assert_contains 'handle/advertiser*{reverse_proxylocalhost:3000' '/advertiser* → 3000'
# Default handle block → 3001 (landing)
assert_contains 'handle{reverse_proxylocalhost:3001' 'default → 3001 (landing)'

# App host
assert_contains 'app.calliotel.ai{reverse_proxy/api/*localhost:8000' 'app /api/* → 8000'
assert_contains 'reverse_proxylocalhost:3000' 'app default → 3000'

if command -v caddy >/dev/null 2>&1; then
  echo "Running: caddy validate --config $CADDY_FILE"
  caddy validate --config "$CADDY_FILE"
else
  echo "SKIP: caddy binary not installed (structural checks passed)"
fi

echo "All Caddy routing checks passed."