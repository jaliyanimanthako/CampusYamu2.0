-- Extra daily calls an admin gives a student (support cases, testers), each with an expiry
-- (campusyamu.memory.store; admin API POST /admin/v1/users/{id}/quota-grants). The student API adds the running
-- grants to the daily limits (campusyamu.api.limits). Revoked grants stay, for the record.
-- Run after 20261202000000_admin_audit_account_status.sql.
-- Apply: Supabase dashboard -> SQL Editor -> paste and run.

create table if not exists public.quota_grants (
    id uuid primary key,
    user_id uuid not null references auth.users (id) on delete cascade,
    action text not null,                   -- chat | ai_recommendations | research | ...
    extra integer not null check (extra > 0),
    expires_at timestamptz not null,
    reason text not null,
    granted_by text not null,               -- the admin's user id (or admin-token)
    created_at timestamptz not null default now(),
    revoked_at timestamptz
);
create index if not exists quota_grants_user on public.quota_grants (user_id);

-- Only the server (SUPABASE_DB_URL) reads and writes it; no policies, so browsers can't.
alter table public.quota_grants enable row level security;
