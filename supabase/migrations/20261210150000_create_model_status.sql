-- One model download status per user. Deleting a user in auth.users deletes their row (CASCADE).

create type public.model_status_value as enum ('pending', 'ready', 'failed');

create table public.model_status (
    user_id    uuid   not null primary key references auth.users (id) on delete cascade,
    vosk_de    public.model_status_value not null default 'pending',
    qwen3      public.model_status_value not null default 'pending',
    updated_at bigint not null
);

-- RLS on and no policies: the public Supabase API cannot read this table.
-- Only the backend has access, and it filters every query by user_id.
alter table public.model_status enable row level security;

-- Defense in depth: the API roles get no table privileges at all.
revoke all on public.model_status from anon, authenticated;
