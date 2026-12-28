-- Notifications: short messages to one student (the bell in the app). Written by the admin API: a message an admin
-- sends, extra daily calls given (quota grant), or a change of the student's plan. Messages to everyone are
-- announcements, not notifications.
-- Until this has been run, students see an empty list, and extra calls and plan changes still work (without the
-- notification; the admin's notes say so). Sending a message by hand answers 503.
-- Run after 20261225000000_search_prints.sql.
-- Apply: Supabase dashboard -> SQL Editor -> paste and run.

create table if not exists public.notifications (
    id uuid primary key,
    user_id uuid not null references auth.users (id) on delete cascade,
    kind text not null,                     -- message | quota_grant | plan
    level text not null default 'info' check (level in ('info', 'warning')),
    title_en text not null,
    title_si text,                          -- null = the app shows the English text
    title_ta text,
    body_en text not null,
    body_si text,
    body_ta text,
    detail jsonb,                           -- the facts of an automatic one, so the app can word it in any language
    created_by text not null,               -- an admin's user id or admin-token (never shown to the student)
    created_at timestamptz not null default now(),
    read_at timestamptz                     -- null = unread
);

create index if not exists notifications_user on public.notifications (user_id, created_at desc);

-- Read and written only by the server (SUPABASE_DB_URL); no policies, so browsers can't reach it.
alter table public.notifications enable row level security;
