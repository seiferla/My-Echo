#!/usr/bin/env bash
# Dead man's switch: Gatus runs on this server, so it cannot report when the whole VM is down.
# This script pings healthchecks.io every minute (cron). If the pings stop (VM down, network
# down) or /health keeps failing, healthchecks.io sends the alarm from outside.
# No ping on failure (no "/fail"): one bad minute is ignored, the grace time in
# healthchecks.io (3 min) decides when it is a real outage.
# Cron (crontab -e):  * * * * * /home/<user>/My-Echo/deploy/heartbeat.sh
set -euo pipefail
cd "$(dirname "$0")"

# Read one value from .env without sourcing it (same as deploy.sh).
env_get() {
  local key="$1"
  grep -E "^${key}=" .env | tail -n 1 | cut -d= -f2- || true
}

PING_URL=$(env_get HEALTHCHECKS_PING_URL)
[[ -n "$PING_URL" ]] || exit 0 # not configured: do nothing
DOMAIN=$(env_get DOMAIN)

if curl -fsS -o /dev/null --max-time 10 "https://$DOMAIN/health"; then
  curl -fsS -o /dev/null --max-time 10 --retry 3 "$PING_URL"
fi
