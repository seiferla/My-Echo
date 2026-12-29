# myEcho Multi-User: Data inventory

Status: 2026-10-28, branch `multiuser`. Goal G8 in [goals.md](goals.md).
Every row is personal data unless it says otherwise. "Account deletion" means the admin
deletes the user in Supabase Auth; all rows follow through `ON DELETE CASCADE` (tested).

| Data | Where it is stored | Purpose | How long / how it is deleted | Who processes it |
|---|---|---|---|---|
| Account: email, password hash, user ID | Supabase Auth, Ireland (`eu-west-1`) | Login | Until account deletion | Supabase |
| Login code by e-mail: e-mail address, 6-digit code | Supabase Auth, Gmail (SMTP), user's mailbox | Login without a password | Code valid 10 minutes, one use. Retention of mail logs depends on the provider | Supabase, Google |
| Session tokens (access + refresh token) | Phone, SecureStore (split into chunks) | Stay signed in | Removed at logout. Access token valid 1 h, see [ADR 0002](adr/0002-supabase-auth-and-database.md) | – |
| Chats and messages (text) | Supabase Postgres, Ireland, table `chats`, `messages` | History on every device | Until the user deletes the chat, or account deletion | Supabase |
| Chats and messages (text), local copy | Phone, file per account (`chats.<user_id>.json`) | Offline use, fast start | Stays after logout. Removed only by uninstalling the app | – |
| Quick phrases and their settings | Supabase Postgres (`phrase_stores`) and phone (`phrases.<user_id>.json`) | Same phrases on every device | Postgres: until account deletion. Phone: stays after logout | Supabase |
| TTS statistics per day (count, characters, duration, no text) | Supabase Postgres (`tts_daily_stats`) and phone | Statistics page | Postgres: until account deletion. Phone: stays after logout | Supabase |
| TTS usage per request (time, provider, voice id, character count, audio bytes, status, durations, no text) | Supabase Postgres (`tts_usage`) | Cost per user and monthly quota (G7) | Until account deletion | Supabase |
| Synthesized audio of messages | Phone only, folder per account (`tts-cache.<user_id>`), at most 100 MB | Replay without network and cost | Oldest files removed above 100 MB, or "Clear cache" in the app. Stays after logout | – |
| Message text sent for speech | In transit: app → backend → Mistral Voxtral | Speech synthesis | Backend does not store it. Mistral retention unknown | Mistral (location and DPA unknown) |
| Backend logs | Backend host (Docker logs) | Operation, errors | Host default. No message text: app logs only lengths, the access log drops the query string (tested) | Host |
| Metrics | Prometheus | Monitoring | 90 days. Route templates and status codes, no user IDs, no text | Own Prometheus |
| Voice sample (1 to 5 uploaded audio files) and voice model (G3) | Mistral (voice clone, `POST /v1/audio/voices`) and Supabase Postgres (`user_voices`, only the `voice_id`, no audio) | Own voice per user | The backend prepares the sample first (two short-lived temp files on our server, for the decoder and for the noise filter, deleted right away; the audio is not stored or logged) and sends only the trimmed (and mildly denoised) WAV to Mistral. Deleted by "Stimme löschen" in the app, or by account deletion ("Konto löschen" → `DELETE /account`, which deletes the Mistral voice and the Supabase user). Mistral keeps the sample per `retention_notice` (1 day) | Mistral, Supabase |

## Open points

- **Mail (SMTP) provider:** Gmail (free account), so there is no data processing agreement with Google. Fine for a few test users; before real users, switch to a provider with such an agreement (EU if possible) and update both privacy files.

- **Mistral:** no data processing agreement found, location of processing unknown. Ask Mistral before real users start.
- **Local data on the phone** stays after logout by design (phrases and statistics would otherwise be lost). A "delete data on this device" option does not exist yet.
- **Account deletion** is possible in the app ("Konto löschen" → `DELETE /account`): it deletes the Supabase user (cascade removes all rows) and the cloned voice at Mistral. The backend needs `SUPABASE_SERVICE_ROLE_KEY` for this.
- **Message text in the URL** (`/stream/tts?text=…`): hidden from the backend access log, but a reverse proxy (Caddy, G4) must not log query strings either.
