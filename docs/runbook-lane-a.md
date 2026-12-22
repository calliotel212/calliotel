# Lane A production runbook

Production host: DigitalOcean droplet **165.227.167.89** (`calliotel.ai`, `app.calliotel.ai`).

## Quick verify

```bash
# Same value as voice PUBLISHER_API_KEY — any one of:
#   PUB_KEY=pub_… bash scripts/verify-lane-a.sh
#   bash scripts/verify-lane-a.sh pub_…
#   PUB_KEY_FILE=~/.lane-a-pub-key bash scripts/verify-lane-a.sh

# On your laptop (HTTPS + ads match + local Caddy snippet test):
PUB_KEY=pub_… bash scripts/verify-lane-a.sh

# On the droplet (host hygiene uses sudo inside the script; pass key without relying on sudo env):
export LANE_A_ON_SERVER=1
export CADDY_CONFIG=/etc/caddy/Caddyfile
export DASHBOARD_DIR=/opt/calliotel/calliotel-dashboard
bash scripts/verify-lane-a.sh pub_…

# Or export vars first — plain `sudo bash …` drops your environment; use -E to preserve it:
export PUB_KEY=pub_…
export LANE_A_ON_SERVER=1
sudo -E bash scripts/verify-lane-a.sh
# Alternative: sudo PUB_KEY=pub_… LANE_A_ON_SERVER=1 bash scripts/verify-lane-a.sh
```

Caddy routing (checked-in snippet): `scripts/caddy-lane-a-example.caddy` — validated by `scripts/test-caddy-routing.sh`.

| Path (apex `calliotel.ai`) | Backend port |
|----------------------------|--------------|
| `/api/*` | 8000 (API) |
| `/advertise*`, `/advertiser*` | 3000 (dashboard Next.js) |
| everything else | 3001 (marketing landing) |

`app.calliotel.ai`: `/api/*` and `/r/*` → 8000, else → 3000. Apex uses `handle /api/*` (not `handle_path`) so `/api/v1/...` reaches FastAPI intact.

Checks **4–5** record a live impression and click events (not a dry run). Override match query with `LANE_A_MATCH_QUERY` if `vehicle beirut` has no active campaign.

## `API_PUBLIC_URL` vs `NEXT_PUBLIC_*` (click URLs)

**Finding (code):** Sponsored `click_url` values are built only on the **API** using `settings.api_public_url` (`API_PUBLIC_URL` in `.env`), not any `NEXT_PUBLIC_*` variable.

```41:44:calliotel-dashboard/backend/app/services/click_token_service.py
def build_click_url(*, campaign_id: str, publisher_id: str | None = None) -> str:
    tok = create_click_token(campaign_id=campaign_id, publisher_id=publisher_id)
    base = settings.api_public_url.rstrip("/")
    return f"{base}/r/{tok}"
```

| Variable | Consumed by | Affects `click_url`? | Redeploy |
|----------|-------------|----------------------|----------|
| `API_PUBLIC_URL` | API container (`Settings.api_public_url`) | **Yes** | Recreate/restart **api** service only |
| `NEXT_PUBLIC_API_URL` | Next.js browser client + build arg for **web** | No (browser → `/api` calls) | Rebuild **web** image if changed |
| `FRONTEND_URL` | API (emails, redirects) | No | API recreate |

After changing `API_PUBLIC_URL` to a new host, run verify check 4 and confirm `click_url` starts with `https://<host>/r/`.

## Fraud dedupe (ops)

Duplicate clicks within 24h per `ip|user_agent|campaign_id` are stored in Redis; the second hit records `invalid_fraud` and **does not debit** the wallet.

The API logs a grep-friendly **WARNING** line (visible under default uvicorn logging):

```text
dedupe_hit=true campaign_id=... fraud_hash=...
```

Handler: `GET /r/{token}` → `app.services.click_tracking_service.process_click_redirect`.

Verify without a funded campaign debit: run check 5 in `scripts/verify-lane-a.sh` and grep API logs.

## Secret / key rotation ordering

1. Back up `.env` before API env changes (avoid `docker compose config` — it expands secrets into plaintext):
   ```bash
   cd /opt/calliotel/calliotel-dashboard
   cp -a .env ~/.lane-a-env-backup-$(date -u +%Y%m%dT%H%M%SZ)
   chmod 600 ~/.lane-a-env-backup-*
   ```
2. Rotate **publisher API key** in one window:
   - Run `python backend/scripts/seed_platform_publisher.py` (or rotate via admin) and note the new raw key.
   - Set the **same** value as `PUBLISHER_API_KEY` in `voice-ai-platform/.env` and restart the voice worker.
   - Update `PUB_KEY` used by verify scripts.
3. Rotate Postgres password, `REDIS_URL`, Resend, etc. as needed; recreate affected containers.
4. Rotate **`JWT_SECRET` last** — invalidates existing user JWTs and click tokens; schedule a quiet window.

Rollback: restore backed-up `.env`, `docker compose up -d` per service; re-run `scripts/verify-lane-a.sh`.

## Rollback checklist

- [ ] Restore previous `.env` from backup
- [ ] `docker compose up -d --no-build` (or prior images if tagged)
- [ ] `sudo systemctl reload caddy`
- [ ] `bash scripts/verify-lane-a.sh` with `LANE_A_ON_SERVER=1`

## References

- `calliotel-landing/docs/deployment-caddy.md` — apex Caddy block
- `calliotel-dashboard/docs/deployment-caddy.md` — `app.calliotel.ai` block
- `calliotel-dashboard/backend/scripts/seed_platform_publisher.py` — platform publisher key