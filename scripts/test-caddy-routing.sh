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

# Apex: preserve /api prefix (handle, not handle_path)
assert_contains 'handle/api/*{reverse_proxylocalhost:8000' '/api/* → 8000'
assert_contains 'handle/r/*{reverse_proxylocalhost:8000' '/r/* → 8000 (click redirects)'
assert_contains 'handle/advertise*{reverse_proxylocalhost:3000' '/advertise* → 3000'
assert_contains 'handle/advertiser*{reverse_proxylocalhost:3000' '/advertiser* → 3000'
assert_contains 'handle{reverse_proxylocalhost:3001' 'default → 3001 (landing)'

# App host (scoped: block after app.calliotel.ai)
app_block="${body#*app.calliotel.ai}"
if [[ "$app_block" == "$body" ]]; then
  echo "FAIL: missing app.calliotel.ai block" >&2
  exit 1
fi
if [[ "$app_block" != *'reverse_proxy/api/*localhost:8000'* ]]; then
  echo "FAIL: app /api/* → 8000" >&2
  exit 1
fi
echo "OK: app /api/* → 8000"
if [[ "$app_block" != *'reverse_proxy/r/*localhost:8000'* ]]; then
  echo "FAIL: app /r/* → 8000" >&2
  exit 1
fi
echo "OK: app /r/* → 8000"
if [[ "$app_block" != *'reverse_proxylocalhost:3000'* ]]; then
  echo "FAIL: app default → 3000" >&2
  exit 1
fi
echo "OK: app default → 3000"

if command -v caddy >/dev/null 2>&1; then
  echo "Running: caddy validate --config $CADDY_FILE"
  caddy validate --config "$CADDY_FILE"
else
  echo "SKIP: caddy binary not installed (structural checks passed)"
fi

echo "All Caddy routing checks passed."