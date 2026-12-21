-- Each student's saved list of courses: the final list they build from the suggestions, in their own order
-- (campusyamu.memory.store, GET/PUT/DELETE /v1/me/list). One row per student; a save replaces the whole list.
-- `version` starts at 1 and goes up by one on every change: a save carries the version it started from and is
-- refused when someone else (another tab or device) saved first, so a stale screen cannot overwrite a newer list.
-- Run after 20261114020000_student_results.sql.
-- Apply: Supabase dashboard -> SQL Editor -> paste and run.

create table if not exists public.student_lists (
    user_id uuid primary key references auth.users (id) on delete cascade,
    uni_codes jsonb not null,
    version integer not null default 1,
    updated_at timestamptz not null default now()
);

alter table public.student_lists enable row level security;
