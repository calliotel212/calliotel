#!/usr/bin/env bash
# Lane A production verification (checks 1–5).
# Checks 1–3 are read-only; 4–5 call live ads match + click redirect (records impression / click events).
# Publisher API key (first match wins):
#   1) first positional argument
#   2) env PUB_KEY
#   3) env PUB_KEY_FILE — read first line, trim whitespace
#
# Examples:
#   PUB_KEY=pub_… bash scripts/verify-lane-a.sh
#   bash scripts/verify-lane-a.sh pub_…
#   sudo -E bash scripts/verify-lane-a.sh          # keep PUB_KEY / LANE_A_ON_SERVER from caller env
#   sudo PUB_KEY=pub_… bash scripts/verify-lane-a.sh
#
# Optional: LANE_A_ON_SERVER=1 for host hygiene (ufw, sshd, ss).
# Optional: CADDY_CONFIG (/etc/caddy/Caddyfile), DASHBOARD_DIR (/opt/calliotel/calliotel-dashboard).
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

ok() { echo -e "${GREEN}OK${NC}: $*"; }
warn() { echo -e "${YELLOW}WARN${NC}: $*"; }
fail() { echo -e "${RED}FAIL${NC}: $*" >&2; exit 1; }

resolve_pub_key() {
  if [[ $# -ge 1 && -n "${1:-}" ]]; then
    printf '%s' "$1" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//'
    return 0
  fi
  if [[ -n "${PUB_KEY:-}" ]]; then
    printf '%s' "$PUB_KEY" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//'
    return 0
  fi
  if [[ -n "${PUB_KEY_FILE:-}" ]]; then
    if [[ ! -r "$PUB_KEY_FILE" ]]; then
      fail "PUB_KEY_FILE not readable: $PUB_KEY_FILE"
    fi
    local line
    line="$(head -n 1 "$PUB_KEY_FILE" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
    if [[ -z "$line" ]]; then
      fail "PUB_KEY_FILE is empty: $PUB_KEY_FILE"
    fi
    printf '%s' "$line"
    return 0
  fi
  fail "Set PUB_KEY, pass key as first argument, or set PUB_KEY_FILE (platform publisher X-Publisher-Api-Key)"
}

PUB_KEY="$(resolve_pub_key "${1:-}")"
export PUB_KEY

LANE_A_ON_SERVER="${LANE_A_ON_SERVER:-0}"
CADDY_CONFIG="${CADDY_CONFIG:-/etc/caddy/Caddyfile}"
DASHBOARD_DIR="${DASHBOARD_DIR:-/opt/calliotel/calliotel-dashboard}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "=== Lane A verify (read-only) ==="

# --- Check 1: Host hygiene (ON SERVER ONLY) ---
check_host_hygiene() {
  echo "--- Check 1: Host hygiene ---"
  if [[ "$LANE_A_ON_SERVER" != "1" ]]; then
    warn "Skipping ufw/sshd/ss binds (set LANE_A_ON_SERVER=1 on the droplet)"
    return 0
  fi

  if command -v ufw >/dev/null 2>&1; then
    sudo ufw status || fail "sudo ufw status failed"
    ok "ufw status"
  else
    warn "ufw not installed"
  fi

  if [[ -r /etc/ssh/sshd_config ]]; then
    if grep -Eiq '^\s*PasswordAuthentication\s+yes' /etc/ssh/sshd_config; then
      fail "sshd PasswordAuthentication appears enabled"
    fi
    ok "sshd PasswordAuthentication not explicitly yes"
  else
    warn "Cannot read /etc/ssh/sshd_config"
  fi

  if command -v ss >/dev/null 2>&1; then
    local db_bind app_bind
    db_bind="$(ss -tlnp 2>/dev/null | grep -E '0\.0\.0\.0:(5432|6379)\b' || true)"
    if [[ -n "$db_bind" ]]; then
      echo "$db_bind" >&2
      fail "Postgres/Redis must not bind 0.0.0.0 (5432|6379)"
    fi
    ok "No 0.0.0.0 bind on 5432|6379"
    app_bind="$(ss -tlnp 2>/dev/null | grep -E '0\.0\.0\.0:(8000|3000|3001)\b' || true)"
    if [[ -n "$app_bind" ]]; then
      warn "Docker may publish app ports on 0.0.0.0 (ensure ufw blocks external access):"
      echo "$app_bind" >&2
    else
      ok "No 0.0.0.0 bind on 8000|3000|3001"
    fi
  else
    warn "ss not available"
  fi
}

# --- Check 2: Env / API_PUBLIC_URL (redacted) ---
check_env_urls() {
  echo "--- Check 2: Dashboard env (redacted) ---"
  local env_file=""
  if [[ -f "$DASHBOARD_DIR/.env" ]]; then
    env_file="$DASHBOARD_DIR/.env"
  elif [[ -f "$ROOT/calliotel-dashboard/.env" ]]; then
    env_file="$ROOT/calliotel-dashboard/.env"
  fi

  if [[ -n "$env_file" ]]; then
    grep -E '^(API_PUBLIC_URL|NEXT_PUBLIC_API_URL|FRONTEND_URL)=' "$env_file" \
      | sed -E 's/(SECRET|PASSWORD|KEY|TOKEN)=[^[:space:]]+/\1=***REDACTED***/Ig' \
      || true
    ok "Printed URL-related keys from $env_file"
  else
    warn "No .env at $DASHBOARD_DIR or repo — checking docker compose env for api"
    if [[ -f "$DASHBOARD_DIR/docker-compose.yml" ]]; then
      docker compose -f "$DASHBOARD_DIR/docker-compose.yml" config 2>/dev/null \
        | grep -E 'API_PUBLIC_URL|NEXT_PUBLIC_API_URL' | head -5 || true
    fi
  fi

  echo "Note: click_url in match API uses backend API_PUBLIC_URL only (see docs/runbook-lane-a.md)."
  echo "      Changing click hosts requires API container recreate; NEXT_PUBLIC_* needs web image rebuild."
}

# --- Check 3: Caddy + HTTPS smoke ---
check_caddy_https() {
  echo "--- Check 3: Caddy + HTTPS ---"
  if [[ "$LANE_A_ON_SERVER" == "1" ]] && [[ -f "$CADDY_CONFIG" ]]; then
    sudo caddy validate --config "$CADDY_CONFIG" || fail "caddy validate"
    ok "caddy validate $CADDY_CONFIG"
    sudo systemctl status caddy --no-pager -l || fail "systemctl status caddy"
    ok "caddy systemd active"
  else
    warn "Skipping caddy validate/systemctl (not on server or missing $CADDY_CONFIG)"
    "$ROOT/scripts/test-caddy-routing.sh" || fail "checked-in Caddy routing test"
  fi

  for url in "https://calliotel.ai/" "https://app.calliotel.ai/advertiser/dashboard"; do
    local code
    code="$(curl -sSI -o /dev/null -w '%{http_code}' "$url" || true)"
    if [[ "$code" =~ ^[23] ]]; then
      ok "curl $url → HTTP $code"
    else
      fail "curl $url → HTTP $code (expected 2xx/3xx)"
    fi
  done
}

# --- Check 4: Ads match click_url prefix ---
click_redirect_code() {
  local target="$1"
  curl -s -o /dev/null -w '%{http_code}' "$target"
}

check_ads_match() {
  echo "--- Check 4: Ads match API (records served impression) ---"
  local query match_url body http_code
  query="${LANE_A_MATCH_QUERY:-vehicle beirut}"
  match_url="https://app.calliotel.ai/api/v1/internal/ads/match?q=$(python3 -c 'import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1]))' "$query")"

  http_code="$(curl -s -o /tmp/lane-a-match.json -w '%{http_code}' \
    -H "X-Publisher-Api-Key: $PUB_KEY" \
    "$match_url")"
  body="$(cat /tmp/lane-a-match.json 2>/dev/null || true)"
  if [[ "$http_code" != "200" ]]; then
    echo "$body" | head -c 500 >&2
    fail "ads match HTTP $http_code (set LANE_A_MATCH_QUERY or ensure active campaign; default: $query)"
  fi

  local click_url
  click_url="$(echo "$body" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("click_url") or "")' 2>/dev/null || true)"
  if [[ -z "$click_url" ]]; then
    echo "$body" | head -c 500 >&2
    fail "match JSON missing click_url (campaign may be unserved — check seed/active campaigns)"
  fi
  if [[ "$click_url" != https://*/r/* ]]; then
    fail "click_url must be https://<host>/r/<token>, got: $click_url"
  fi
  ok "click_url prefix valid: ${click_url:0:60}..."

  # Store for check 5
  VERIFY_LANE_A_CLICK_URL="$click_url"
  export VERIFY_LANE_A_CLICK_URL
}

# --- Check 5: Fraud dedupe (double click) ---
check_fraud_dedupe() {
  echo "--- Check 5: Fraud dedupe (double GET same click_url) ---"
  local url="${VERIFY_LANE_A_CLICK_URL:-}"
  if [[ -z "$url" ]]; then
    fail "No click_url from check 4"
  fi

  local code1 code2
  code1="$(click_redirect_code "$url")"
  if [[ ! "$code1" =~ ^30[0-9]$ ]]; then
    fail "first click redirect HTTP $code1 (expected 3xx; check Caddy /r/* → API)"
  fi
  code2="$(click_redirect_code "$url")"
  if [[ ! "$code2" =~ ^30[0-9]$ ]]; then
    fail "second click redirect HTTP $code2 (expected 3xx)"
  fi
  ok "Duplicate GET to click redirect returned 3xx ($code1 / $code2)"

  if [[ "$LANE_A_ON_SERVER" == "1" ]]; then
    sleep 2
    local recent_logs
    recent_logs="$(docker compose -f "$DASHBOARD_DIR/docker-compose.yml" logs api --since 90s 2>/dev/null || true)"
    if echo "$recent_logs" | grep -q 'dedupe_hit=true'; then
      ok "dedupe_hit=true in API logs (last 90s)"
    else
      fail "dedupe_hit=true not in API logs since duplicate clicks (Redis up? API logging?)"
    fi
  else
    warn "From laptop: re-run with LANE_A_ON_SERVER=1 to assert dedupe_hit=true in API logs"
  fi
}

check_host_hygiene
check_env_urls
check_caddy_https
check_ads_match
check_fraud_dedupe

echo -e "${GREEN}Lane A verification finished successfully.${NC}"