#!/usr/bin/env bash
# Lane A production read-only verification (checks 1–5).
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
    ufw status || fail "ufw status failed"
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
  local bad
  bad="$(ss -tlnp 2>/dev/null | grep -E '0\.0\.0\.0:(5432|6379|8000|3000|3001)\b' || true)"
    if [[ -n "$bad" ]]; then
      echo "$bad" >&2
      fail "Services bound on 0.0.0.0 for ports 5432|6379|8000|3000|3001 (expect localhost-only or docker bridge)"
    fi
    ok "No public 0.0.0.0 binds on 5432|6379|8000|3000|3001"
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
    systemctl status caddy --no-pager -l || fail "systemctl status caddy"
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
check_ads_match() {
  echo "--- Check 4: Ads match API ---"
  local body
  body="$(curl -sf \
    -H "X-Publisher-Api-Key: $PUB_KEY" \
    "https://app.calliotel.ai/api/v1/internal/ads/match?q=vehicle%20beirut")" \
    || fail "ads match request failed"

  local click_url
  click_url="$(echo "$body" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("click_url") or "")' 2>/dev/null || true)"
  if [[ -z "$click_url" ]]; then
    echo "$body" | head -c 500 >&2
    fail "match JSON missing click_url (campaign may be unserved — check seed/active campaigns)"
  fi
  if [[ "$click_url" != https://app.calliotel.ai/r/* ]] && [[ "$click_url" != https://calliotel.ai/r/* ]]; then
    fail "click_url does not start with https://app.calliotel.ai/r/ or apex /r/: $click_url"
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

  curl -s -o /dev/null -w '' "$url" || true
  curl -s -o /dev/null -w '' "$url" || true
  ok "Issued duplicate GET to click redirect (same machine)"

  if [[ "$LANE_A_ON_SERVER" == "1" ]]; then
    echo "On server, confirm API logs contain dedupe_hit=true within 24h window, e.g.:"
    echo "  docker compose -f $DASHBOARD_DIR/docker-compose.yml logs api --tail=200 | grep dedupe_hit=true"
    if docker compose -f "$DASHBOARD_DIR/docker-compose.yml" logs api --tail=300 2>/dev/null | grep -q 'dedupe_hit=true'; then
      ok "dedupe_hit=true seen in recent API logs"
    else
      warn "dedupe_hit=true not found in last 300 log lines (Redis down, first run after deploy, or no funded campaign debit path)"
    fi
  else
    warn "From laptop: dedupe log is on server API container — run with LANE_A_ON_SERVER=1 or grep logs manually"
  fi
}

check_host_hygiene
check_env_urls
check_caddy_https
check_ads_match
check_fraud_dedupe

echo -e "${GREEN}Lane A verification finished successfully.${NC}"