-- Each student's own order of Uni-Codes and its latest check (campusyamu.memory.store,
-- POST /v1/recommendations/my-order, GET /v1/me/order), so the app can show it again after a reload or
-- on another device. One row per student; a new check replaces it. Run after
-- 20261114020000_student_results.sql.
-- Apply: Supabase dashboard -> SQL Editor -> paste and run.

create table if not exists public.student_orders (
    user_id uuid primary key references auth.users (id) on delete cascade,
    uni_codes jsonb not null,
    result jsonb not null,
    saved_at timestamptz not null default now()
);

alter table public.student_orders enable row level security;
