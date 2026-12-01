-- One row per TTS request (G7): cost per user and monthly quota. Never stores the message text.
-- Deleting a user in auth.users deletes their usage rows (CASCADE).

create table public.tts_usage (
    id             bigint generated always as identity primary key,
    user_id        uuid        not null references auth.users (id) on delete cascade,
    created_at     timestamptz not null default now(),
    provider       text        not null check (provider in ('mistral', 'mock')),
    -- null = default voice. Mistral reports no usage per voice, so we keep it ourselves.
    voice_id       text,
    -- Characters sent to the provider (after emotion tags): this is what Mistral bills.
    chars          integer     not null check (chars >= 0),
    -- Audio bytes streamed to the client.
    bytes          integer     not null check (bytes >= 0),
    status         text        not null check (status in ('ok', 'provider_error', 'aborted', 'error')),
    -- Provider HTTP status on provider_error, else null.
    http_status    integer,
    duration_ms    integer     not null,
    -- null when no audio arrived.
    first_audio_ms integer
);

create index tts_usage_user_created_idx on public.tts_usage (user_id, created_at);

-- RLS on and no policies: the public Supabase API cannot read this table.
-- Only the backend has access, and it filters every query by user_id.
alter table public.tts_usage enable row level security;

-- Defense in depth: the API roles get no table privileges at all.
revoke all on public.tts_usage from anon, authenticated;
