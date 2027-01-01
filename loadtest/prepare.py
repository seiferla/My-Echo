"""Test users and tokens for the load test.

Creates users lt-user-001@loadtest.local ... if missing, clears their data and issues their
tokens BEFORE the test, so there are no logins during the run (ADR 0002).

    python loadtest/prepare.py [count]     # default 5, tokens go to loadtest/.tokens.json
    python loadtest/prepare.py cleanup     # deletes all test users and their data (and the E3 voice, if any)

Setup E3 (real Mistral TTS, one shared cloned voice for all test users):
    python loadtest/prepare.py voice-create <audio-file> --name X --consent-own-voice
    python loadtest/prepare.py voice-delete
    python loadtest/prepare.py usage-total --since 2026-12-20T09:00:00Z
"""
import argparse
import asyncio
import hashlib
import hmac
import base64
import datetime
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import asyncpg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOMAIN = "loadtest.local"
VOICE_FILE = os.path.join(ROOT, "loadtest", ".e3-voice.json")  # voice id of setup E3 (git-ignored)
MAX_VOICE_BYTES = 10 * 1024 * 1024
# The backend does not check the format (default sample name is sample.wav); WAV and MP3 are the usual voice samples.
ALLOWED_AUDIO_SUFFIXES = {".wav", ".mp3"}


def test_password(settings: dict) -> str:
    """Password of the throwaway users. Derived from the project's secret key, so it is not in the
    repo and stays the same between two runs on the same project."""
    digest = hmac.new(settings["SUPABASE_SECRET_KEY"].encode(), b"loadtest-user", hashlib.sha256).hexdigest()
    return f"Lt1!{digest[:32]}"


def load_settings(repo_root: str) -> dict:
    """Reads the settings from the environment, or locally from `supabase status`."""
    keys = ["SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY", "DATABASE_URL"]
    settings = {k: os.getenv(k) for k in keys}
    if all(settings.values()):
        return settings
    if any(settings.values()):  # half a cloud setup must never be mixed with the local stack
        missing = [k for k, v in settings.items() if not v]
        raise SystemExit(f"incomplete settings: {', '.join(missing)} missing. Set all four or none.")
    out = subprocess.run(["npx", "--yes", "supabase", "status", "-o", "env"], cwd=repo_root,
                         capture_output=True, text=True, check=True).stdout
    status = {k: v.strip().strip('"')
              for k, v in (line.split("=", 1) for line in out.splitlines() if "=" in line)}
    settings["SUPABASE_URL"] = settings["SUPABASE_URL"] or status["API_URL"]
    settings["SUPABASE_PUBLISHABLE_KEY"] = settings["SUPABASE_PUBLISHABLE_KEY"] or status["PUBLISHABLE_KEY"]
    settings["SUPABASE_SECRET_KEY"] = settings["SUPABASE_SECRET_KEY"] or status["SECRET_KEY"]
    settings["DATABASE_URL"] = settings["DATABASE_URL"] or status["DB_URL"]
    return settings


def email(i: int) -> str:
    return f"lt-user-{i:03d}@{DOMAIN}"


def _post(url: str, headers: dict, body: dict) -> tuple[int, dict]:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=15) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _with_db(settings: dict, action):
    """Runs `action(conn)` on the database and closes the connection afterwards."""
    async def run():
        conn = await asyncpg.connect(settings["DATABASE_URL"])
        try:
            return await action(conn)
        finally:
            await conn.close()
    return asyncio.run(run())


def ensure_users(settings: dict, count: int) -> None:
    secret = settings["SUPABASE_SECRET_KEY"]
    for i in range(1, count + 1):
        status, body = _post(
            f"{settings['SUPABASE_URL']}/auth/v1/admin/users",
            {"apikey": secret, "Authorization": f"Bearer {secret}"},
            {"email": email(i), "password": test_password(settings), "email_confirm": True},
        )
        if status not in (200, 201, 422):  # 422 = user exists already
            raise SystemExit(f"could not create {email(i)}: HTTP {status} {body}")


def issue_tokens(settings: dict, count: int) -> list[dict]:
    # Supabase Cloud limits logins per IP like a token bucket: a small burst (about 30), then
    # a steady rate of limit/300 per second (1000 per 5 min = 3.3/s). A pause keeps us below it.
    pause = float(os.environ.get("LOADTEST_LOGIN_PAUSE", "0"))
    tokens = []
    for i in range(1, count + 1):
        if i > 1 and pause > 0:
            time.sleep(pause)
        status, body = _post(
            f"{settings['SUPABASE_URL']}/auth/v1/token?grant_type=password",
            {"apikey": settings["SUPABASE_PUBLISHABLE_KEY"]},
            {"email": email(i), "password": test_password(settings)},
        )
        if status != 200:
            raise SystemExit(f"login of {email(i)} failed: HTTP {status} (old test users? run: prepare.py cleanup)")
        tokens.append({"index": i, "user_id": body["user"]["id"], "token": body["access_token"]})
    return tokens


def clean_data(settings: dict) -> int:
    """Deletes chats, phrases and stats of the test users. Returns the number of deleted chats."""
    async def action(conn):
        ids = [r["id"] for r in await conn.fetch(
            "SELECT id FROM auth.users WHERE email LIKE $1", f"%@{DOMAIN}")]
        deleted = await conn.fetchval(
            "WITH d AS (DELETE FROM public.chats WHERE user_id = ANY($1::uuid[]) RETURNING 1) "
            "SELECT count(*) FROM d", ids)
        await conn.execute("DELETE FROM public.phrase_stores WHERE user_id = ANY($1::uuid[])", ids)
        await conn.execute("DELETE FROM public.tts_daily_stats WHERE user_id = ANY($1::uuid[])", ids)
        return deleted
    return _with_db(settings, action)


def delete_users(settings: dict) -> int:
    """Deletes all test users. Their data goes with them (ON DELETE CASCADE)."""
    return _with_db(settings, lambda conn: conn.fetchval(
        "WITH d AS (DELETE FROM auth.users WHERE email LIKE $1 RETURNING 1) SELECT count(*) FROM d",
        f"%@{DOMAIN}"))


def prepare(settings: dict, count: int, tokens_path: str) -> None:
    ensure_users(settings, count)
    clean_data(settings)
    tokens = issue_tokens(settings, count)
    os.makedirs(os.path.dirname(os.path.abspath(tokens_path)), exist_ok=True)
    with open(tokens_path, "w") as f:
        json.dump(tokens, f)


# --- Setup E3: one shared cloned voice -------------------------------------

def _mistral():
    """Imports the backend's Mistral client only when needed, so the tests need no API key."""
    sys.path.insert(0, os.path.join(ROOT, "backend"))
    import mistral_tts  # reads TTS_API_KEY at import
    return mistral_tts


def read_voice() -> dict:
    if not os.path.exists(VOICE_FILE):
        raise SystemExit("no voice yet: run prepare.py voice-create first")
    with open(VOICE_FILE) as f:
        return json.load(f)


def create_voice_file(audio_path: str, name: str, consent: bool) -> str:
    """Clones the voice once at Mistral and remembers its id in VOICE_FILE. Returns the voice id."""
    if not consent:
        raise SystemExit("refused: add --consent-own-voice. Only use your own voice, or one you have consent for.")
    if os.path.exists(VOICE_FILE):
        raise SystemExit(f"{VOICE_FILE} exists already. Run prepare.py voice-delete first.")
    path = Path(audio_path).expanduser().resolve()
    if not path.is_file() or path.suffix.lower() not in ALLOWED_AUDIO_SUFFIXES:
        raise SystemExit(f"audio must be an existing file of type {', '.join(sorted(ALLOWED_AUDIO_SUFFIXES))}")
    if path.stat().st_size > MAX_VOICE_BYTES:
        raise SystemExit("audio file is larger than 10 MB")
    if not os.getenv("TTS_API_KEY"):
        raise SystemExit("TTS_API_KEY is not set (source loadtest/.env.e2 first)")
    sample_b64 = base64.b64encode(path.read_bytes()).decode()
    voice_id = asyncio.run(_mistral().create_voice(sample_b64, path.name, name))
    with open(VOICE_FILE, "w") as f:
        json.dump({"voice_id": voice_id, "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat()}, f)
    return voice_id


def assign_voice(settings: dict, count: int) -> None:
    """Gives lt-user-001..count the shared voice (same SQL as db.set_user_voice in the backend)."""
    voice_id = read_voice()["voice_id"]
    now = int(time.time() * 1000)

    async def action(conn):
        ids = [r["id"] for r in await conn.fetch(
            "SELECT id FROM auth.users WHERE email = ANY($1::text[])", [email(i) for i in range(1, count + 1)])]
        for user_id in ids:
            await conn.execute(
                """INSERT INTO user_voices (user_id, voice_id, name, created_at, consented_at)
                   VALUES ($1, $2, $3, $4, $5)
                   ON CONFLICT (user_id) DO UPDATE SET
                       voice_id = EXCLUDED.voice_id, name = EXCLUDED.name,
                       created_at = EXCLUDED.created_at, consented_at = EXCLUDED.consented_at""",
                user_id, voice_id, "loadtest shared voice", now, now)
        return len(ids)
    if _with_db(settings, action) != count:
        raise SystemExit("could not assign the voice: not all test users exist")


def _foreign_voice_users(settings: dict, voice_id: str) -> int:
    """Number of users who are NOT load test users but use this voice id."""
    return _with_db(settings, lambda conn: conn.fetchval(
        "SELECT count(*) FROM user_voices v WHERE v.voice_id = $1 AND NOT EXISTS "
        "(SELECT 1 FROM auth.users u WHERE u.id = v.user_id AND u.email LIKE $2)", voice_id, f"%@{DOMAIN}"))


def _delete_test_voice_rows(settings: dict) -> int:
    return _with_db(settings, lambda conn: conn.fetchval(
        "WITH d AS (DELETE FROM user_voices WHERE user_id IN "
        "(SELECT id FROM auth.users WHERE email LIKE $1) RETURNING 1) SELECT count(*) FROM d", f"%@{DOMAIN}"))


def delete_voice_everywhere(settings: dict) -> None:
    """Deletes the shared voice at Mistral, the test users' voice rows and VOICE_FILE.

    Does it directly (not through DELETE /voice or /account), so no real user can be touched.
    """
    voice_id = read_voice()["voice_id"]
    if _foreign_voice_users(settings, voice_id):
        raise SystemExit("refused: a user who is not a load test user uses this voice id. Check user_voices by hand.")
    try:
        asyncio.run(_mistral().delete_voice(voice_id))
    except Exception as e:
        if getattr(getattr(e, "response", None), "status_code", None) != 404:  # 404 = already gone
            raise SystemExit(f"could not delete the voice at Mistral ({type(e).__name__}). "
                             "The id file is kept so you can try again.") from None
        print("voice was already gone at Mistral")
    print(f"deleted {_delete_test_voice_rows(settings)} voice rows of test users")
    os.remove(VOICE_FILE)


def usage_total(settings: dict, since: datetime.datetime) -> list[tuple]:
    """(provider, status, requests, chars) of the test users since `since`, for the billing comparison."""
    async def action(conn):
        records = await conn.fetch(
            "SELECT t.provider, t.status, count(*) AS requests, sum(t.chars) AS chars FROM public.tts_usage t "
            "JOIN auth.users u ON u.id = t.user_id WHERE u.email LIKE $1 AND t.created_at >= $2 "
            "GROUP BY 1, 2 ORDER BY 1, 2", f"%@{DOMAIN}", since)
        return [(r["provider"], r["status"], r["requests"], r["chars"]) for r in records]
    return _with_db(settings, action)


def parse_utc(text: str) -> datetime.datetime:
    """ISO time; a missing time zone means UTC."""
    t = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else ""
    if cmd == "voice-create":
        p = argparse.ArgumentParser(prog="prepare.py voice-create")
        p.add_argument("audio_file")
        p.add_argument("--name", required=True)
        p.add_argument("--consent-own-voice", action="store_true")
        a = p.parse_args(argv[1:])
        create_voice_file(a.audio_file, a.name, a.consent_own_voice)
        print(f"voice created, id saved in {VOICE_FILE} (not committed)")
        return
    cfg = load_settings(ROOT)
    if cmd == "cleanup":
        if os.path.exists(VOICE_FILE):
            delete_voice_everywhere(cfg)
        print(f"deleted {delete_users(cfg)} load test users (their data went with them)")
    elif cmd == "voice-delete":
        delete_voice_everywhere(cfg)
    elif cmd == "usage-total":
        p = argparse.ArgumentParser(prog="prepare.py usage-total")
        p.add_argument("--since", required=True, help="ISO time in UTC, e.g. 2026-12-20T09:00:00Z")
        rows = usage_total(cfg, parse_utc(p.parse_args(argv[1:]).since))
        for provider, status, requests, chars in rows:
            print(f"{provider:8} {status:15} {requests:6} requests {chars:8} chars")
        print(f"total {sum(r[3] for r in rows)} chars (compare with the Mistral billing)")
    else:
        n = int(cmd) if cmd else 5
        prepare(cfg, n, os.path.join(ROOT, "loadtest", ".tokens.json"))
        print(f"{n} users ready, tokens in loadtest/.tokens.json (not committed)")


if __name__ == "__main__":
    main(sys.argv[1:])
