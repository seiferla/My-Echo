# Deploy myEcho backend (VM + Docker Compose + Caddy)

Database and auth are at Supabase. The server only runs the backend and Caddy (HTTPS).
The backend image is built on the server from `backend/` (branch `multiuser`).

```
App ──HTTPS──> Caddy (:443) ──> backend (:4444, not public) ──> Supabase Postgres (pooler)
 └──────────── login ─────────────────────────────────────────> Supabase Auth
```

## 1. Once, in the Supabase dashboard

- Authentication: turn **sign-ups off**. Create users by hand (confirmed e-mail).
- Authentication > Sessions: access token 3600 s, refresh token rotation on (ADR 0002).
- Project settings > Data API: turn it off (the app only talks to the backend).
- Database > Advisors > Security: no "RLS disabled" warning.
- Optional, after the backend works: Database > Network Restrictions -> only the server IP.

### E-mail code login

The app signs in with a 6-digit code by e-mail. Do these steps once in the dashboard
(`supabase/config.toml` only covers the local setup):

1. Set up **custom SMTP** (Authentication > Emails > SMTP settings). The built-in sender only mails
   project team members and is heavily rate limited. Set up SPF and DKIM for your sender domain.
2. Paste `supabase/templates/code.html` into the templates **Magic link or OTP** and **Confirm sign up**,
   with the subject "Dein Anmeldecode für myEcho".
3. Email provider **on**, OTP length **6**, OTP expiry **600 s**. Sign-ups stay **off**.
4. New user: run `./add-user.sh name@example.com` in `deploy/`. It creates a confirmed account
   without a password. Do **not** use **Invite**: unconfirmed users cannot get a code.
5. Users who were invited but never confirmed: check that they have no data, then delete and
   create them again. Deleting a user cascades to all of their data.

## 2. Once, DNS

A record for your domain -> server IP. Check: `dig +short <domain>`.
DuckDNS is fine for tests (duckdns.org, set "current ip").

## 3. Once, on the server

```bash
git clone -b multiuser https://github.com/seiferla/My-Echo.git && cd My-Echo/deploy
sudo bash setup.sh          # Docker, firewall, fail2ban, docker group
exit                        # log in again so the docker group works
```

```bash
cd ~/My-Echo/deploy
cp .env.example .env && nano .env
./deploy.sh
```

`deploy.sh` checks `.env`, pulls the code, applies `supabase/migrations`, builds and starts
the containers, and tests `/health` (200), `/chats` (401) and `/docs` (not public).
It prints how long the deploy took (G4).

## Update

```bash
cd ~/My-Echo/deploy && ./deploy.sh
```

Do not edit files on the server. Change them in the repo, push, then run `./deploy.sh`.

## Logs

```bash
docker compose ps
docker compose logs backend --tail 50
docker compose logs caddy --tail 50
```

| Problem | Cause |
|---|---|
| `tenant/user ... not found` | `DATABASE_URL` user is not `postgres.<project-ref>` |
| `Network is unreachable` | direct connection (IPv6) used; use the Session pooler |
| `password authentication failed` | wrong password, or special characters not URL-encoded |
| Caddy certificate error | DNS does not point to the server, or port 80 blocked |
| `permission denied ... docker.sock` | not logged in again after `setup.sh` |

## Traces (Jaeger)

Every request gets a trace: a timeline with its steps (e.g. the call to Mistral). Traces stay in memory
(max 5000, lost on restart). **No message text** is recorded: the query string is removed (`backend/tracing.py`,
tested in `test_tracing.py`). `/health` and `/metrics` are not traced.

The UI listens only on the server (`127.0.0.1:16686`). Open it through an SSH tunnel:

```bash
ssh -L 16686:localhost:16686 <user>@<server>      # then open http://localhost:16686
```

In the UI choose service `myecho-backend` and click *Find Traces*. To turn it off, set
`OTEL_EXPORTER_OTLP_ENDPOINT=` (empty) in `.env` and run `./deploy.sh`.

## Monitoring + alerts

**Where to look (through the SSH tunnel, see the tunnel line in the monitoring section):**
- `http://localhost:3000`: Grafana, the dashboards. Login: `admin` and `GRAFANA_ADMIN_PASSWORD` from `deploy/.env`. Open "Dashboards", then "myEcho - server and requests".
- Raw queries: in Grafana open "Explore" (compass icon). Ports 3000 and 9093 are only open on the server.
- Prometheus has no port of its own. To check that all scrape targets are `UP`, on the server run: `docker exec myecho-prometheus wget -qO- 'http://localhost:9090/api/v1/query?query=up'`
- `http://localhost:9093`: Alertmanager, active alerts.
- node-exporter (port 9100) has no public or tunnel port. Prometheus reads it inside Docker.

**Server resources (paste into Grafana, "Explore"):**
- CPU used (%): `100 - (avg(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)`
- RAM used (%): `100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)`
- Disk used (%): `100 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"} * 100)`
- Time to first audio (s, average over 5 min): `sum(rate(tts_first_audio_seconds_sum[5m])) / sum(rate(tts_first_audio_seconds_count[5m]))`. The histogram `tts_first_audio_seconds` has one label, `provider`, and counts only requests of signed-in users that really got audio.

Five parts, all free:

| Part | Checks | Alarm via |
|---|---|---|
| **Gatus** (container `myecho-gatus`, config `gatus/config.yaml`) | public `/health` + TLS certificate, backend direct, Mistral, Supabase | ntfy push |
| **Prometheus + Alertmanager** (deploy/monitoring/) | request spikes (RequestSpike, TtsRequestSpike) | ntfy push (same topic) |
| **Prometheus + node-exporter** (deploy/monitoring/) | server CPU, RAM, disk, network (dashboard only, no alarm yet) | — |
| **Grafana** (deploy/monitoring/) | dashboard "myEcho - server and requests": CPU, RAM, disk, network, requests, errors, latency, time to first audio | — |
| **heartbeat.sh** (cron, every minute) | whole VM down, or `/health` fails | healthchecks.io (e-mail/push) |

Gatus checks every 30 s and alarms after 4 failed checks in a row (~2 min), also for Mistral
(voice is the core feature). One short hiccup, e.g. a restart during deploy, gives no alarm.
It sends a second message when it works again.

Once:

1. ntfy: install the ntfy app, create a topic name with `echo myecho-$(openssl rand -hex 12)`,
   subscribe to it in the app, put it into `.env` as `NTFY_TOPIC`.
2. healthchecks.io: create a check (period 1 min, grace 3 min), copy the ping URL into `.env`
   as `HEALTHCHECKS_PING_URL`, add a cron line (`crontab -e`):

   ```
   * * * * * /home/<user>/My-Echo/deploy/heartbeat.sh
   ```

3. `./deploy.sh`

Test the alarm: `docker compose stop backend`, wait ~2 min (push arrives), then `docker compose start backend`.

Prometheus + Alertmanager start separately, from the repo root (needs `NTFY_TOPIC` from `deploy/.env`).

First create the token file from `deploy/.env` (the value is not printed):

```bash
install -m 644 /dev/null deploy/monitoring/secrets/metrics_token
grep '^METRICS_TOKEN=' deploy/.env | cut -d= -f2- > deploy/monitoring/secrets/metrics_token
```

Prometheus runs as user `nobody`, so the file must be readable (644). It must be a file, not a directory, or Docker creates a directory. The file is git-ignored.

Then start:

```bash
docker compose --env-file deploy/.env -f deploy/monitoring/docker-compose.yml up -d
ssh -L 3000:localhost:3000 -L 9093:localhost:9093 <user>@<server>   # Grafana :3000, Alertmanager :9093
```

Test the push path: send a test alert, run ON THE SERVER. The push should arrive on the phone within about 1 minute.

```bash
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ); END=$(date -u -d '+5 min' +%Y-%m-%dT%H:%M:%SZ)
curl -s -X POST http://localhost:9093/api/v2/alerts -H 'Content-Type: application/json' -d "[{\"labels\":{\"alertname\":\"TestAlert\",\"severity\":\"warning\"},\"annotations\":{\"summary\":\"Test alert from myEcho\"},\"startsAt\":\"$NOW\",\"endsAt\":\"$END\"}]"
```

If no push arrives, check `docker logs myecho-alertmanager`; the ntfy template name is not yet confirmed.

Gatus web UI (not public), from your laptop:

```bash
ssh -L 8080:localhost:8080 <user>@<server>   # then open http://localhost:8080
```

## Backup / restore (G4)

```bash
./backup.sh          # backup -> backups/myecho-<time>.dump (keeps the newest 14)
./backup.sh verify   # backup + restore into a throwaway Postgres + compare (the G4 restore test)
```

`verify` compares the row count of every table with the source and checks that RLS is on for
every restored table. It prints `RESTORE TEST PASSED` or fails with exit code 1.
It restores only into a throwaway container, never into production.
To restore into your own test database: `./backup.sh restore backups/<file>.dump "<test-db-url>"`.

Daily backup with cron (`crontab -e`):

```
0 3 * * * cd /home/<user>/My-Echo/deploy && ./backup.sh >> backups/backup.log 2>&1
```

Backups contain user data. Keep them on the server or in encrypted storage only.
Note: `auth.users` (accounts, passwords) is owned by Supabase and is not in this backup.

## Terraform (optional, Hetzner: empty project -> running VM)

See `terraform/`. It creates the VM and firewall, clones `multiuser` and runs `setup.sh`.
You still copy `.env` to the VM and run `./deploy.sh` (secrets stay out of the repo).
