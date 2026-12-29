#!/usr/bin/env bash
# Creates a confirmed account without a password. The user then signs in with the e-mail code.
# Usage (on the server): ./add-user.sh name@example.com
# Reads SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY from the environment or from .env.
set -euo pipefail
cd "$(dirname "$0")"

# Read one value from .env without sourcing it (same as deploy.sh).
env_get() {
  local key="$1"
  grep -E "^${key}=" .env 2>/dev/null | tail -n 1 | cut -d= -f2- || true
}

die() { echo "Error: $1" >&2; exit 1; }

[[ $# -eq 1 ]] || die "usage: $0 name@example.com"
email="$1"
# No quotes or backslashes: the address goes into JSON as it is.
[[ "$email" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] || die "this is not a valid e-mail address"

url="${SUPABASE_URL:-$(env_get SUPABASE_URL)}"
key="${SUPABASE_SERVICE_ROLE_KEY:-$(env_get SUPABASE_SERVICE_ROLE_KEY)}"
[[ -n "$url" && -n "$key" ]] || die "SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is missing"

# The key goes to curl through stdin, so it does not show up in the process list.
status=$(printf 'header = "apikey: %s"\nheader = "Authorization: Bearer %s"\n' "$key" "$key" |
  curl --config - --silent --show-error --max-time 20 --output /dev/null --write-out '%{http_code}' \
    --header 'Content-Type: application/json' \
    --data "{\"email\":\"${email}\",\"email_confirm\":true}" \
    "${url%/}/auth/v1/admin/users")

case "$status" in
  200) echo "Created. The user can now sign in with the e-mail code." ;;
  422) die "not created: an account with this address already exists (or it was refused)" ;;
  401 | 403) die "not allowed: check SUPABASE_SERVICE_ROLE_KEY" ;;
  *) die "not created (HTTP $status)" ;;
esac
