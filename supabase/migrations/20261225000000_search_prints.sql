-- Account sharing, stage 1 (measure only, nothing is blocked): short fingerprints of the results each account
-- searched with (campusyamu.api.account_sharing), so the admin panel can list accounts that searched for several
-- different students (GET /admin/v1/users/sharing). Only hashes are kept, never the marks.
--   profile  stream + A/L subjects with grades + Z-score + admission district (one row per account and profile)
--   core     stream + A/L subject names + admission district (a student can't change these)
-- Until this has been run, searches are still saved; only the fingerprints are skipped (a warning in the API log).
-- Run after 20261214000000_student_lists.sql.
-- Apply: Supabase dashboard -> SQL Editor -> paste and run.

create table if not exists public.search_prints (
    user_id uuid not null references auth.users (id) on delete cascade,
    profile text not null,
    core text not null,
    first_seen timestamptz not null default now(),
    last_seen timestamptz not null default now(),
    searches integer not null default 1,
    primary key (user_id, profile)
);

create index if not exists search_prints_last_seen on public.search_prints (last_seen);

-- Read and written only by the server (SUPABASE_DB_URL); no policies, so browsers can't reach it.
alter table public.search_prints enable row level security;
