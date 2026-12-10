-- One model download status per user. Deleting a user in auth.users deletes their row (CASCADE).

create table public.model_status (
    user_id    uuid   not null primary key references auth.users (id) on delete cascade,
    vosk_de    text   not null default 'pending' check (vosk_de in ('pending', 'ready', 'failed')),
    qwen3      text   not null default 'pending' check (qwen3 in ('pending', 'ready', 'failed')),
    updated_at bigint not null
);

-- RLS on and no policies: the public Supabase API cannot read this table.
-- Only the backend has access, and it filters every query by user_id.
alter table public.model_status enable row level security;

-- Defense in depth: the API roles get no table privileges at all.
revoke all on public.model_status from anon, authenticated;
