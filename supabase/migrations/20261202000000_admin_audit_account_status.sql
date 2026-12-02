-- Admin foundations (campusyamu.memory.store, used by the admin API and the student API's sign-in check).
--   admin_audit     what admins did: who, what, to which user, why, details (newest first in the admin panel)
--   account_status  a student's account status set by an admin: active or suspended (and until when); the student
--                   API refuses a suspended account within a minute, even with a sign-in token that is still valid
-- Run after 20261114020000_student_results.sql.
-- Apply: Supabase dashboard -> SQL Editor -> paste and run.

create table if not exists public.admin_audit (
    id uuid primary key,
    at timestamptz not null default now(),
    admin_id text not null,                 -- a Supabase user id, "admin-token" or "local"
    via text not null,                      -- supabase | token | local
    email text,
    action text not null,                   -- e.g. rule.decide, edition.switch, user.role
    target_user uuid,                       -- the student the action was about, if any (kept after they are deleted)
    reason text,
    detail jsonb not null default '{}'::jsonb
);
create index if not exists admin_audit_at on public.admin_audit (at desc);
create index if not exists admin_audit_target on public.admin_audit (target_user);

create table if not exists public.account_status (
    user_id uuid primary key references auth.users (id) on delete cascade,
    status text not null check (status in ('active', 'suspended')),
    reason text,
    until timestamptz,                      -- suspended until then; null = until reactivated
    updated_by text not null,
    updated_at timestamptz not null default now()
);

-- Only the server (SUPABASE_DB_URL) reads and writes these; no policies, so browsers can't.
alter table public.admin_audit enable row level security;
alter table public.account_status enable row level security;
