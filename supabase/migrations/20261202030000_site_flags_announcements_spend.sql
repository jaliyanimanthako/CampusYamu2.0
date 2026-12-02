-- Site operations (campusyamu.memory.store; set in the admin panel, read by the student API):
--   app_flags      site switches, one row each: maintenance, signups, languages, features (paused AI features),
--                  budget (daily / monthly AI spend limits and what to pause), cost_alerts (the alerts already sent)
--   announcements  site-wide notices in English, Sinhala and Tamil, each with a start and an end
--   llm_spend      what the AI calls cost, per day (Sri Lanka time), feature and model: calls, tokens, USD
--                  (recorded by the student API on every AI call, so budgets don't wait for Langfuse)
-- Run after 20261202020000_plans_subscriptions.sql.
-- Apply: Supabase dashboard -> SQL Editor -> paste and run.

create table if not exists public.app_flags (
    key text primary key,
    value jsonb not null,
    updated_by text not null,               -- an admin's user id, admin-token, or "budget" (automatic pause)
    updated_at timestamptz not null default now()
);

create table if not exists public.announcements (
    id uuid primary key,
    text_en text not null,
    text_si text,
    text_ta text,
    level text not null check (level in ('info', 'warning')),
    starts_at timestamptz not null,
    ends_at timestamptz,                    -- null = until ended by an admin
    dismissible boolean not null default true,
    created_by text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index if not exists announcements_live on public.announcements (starts_at, ends_at);

create table if not exists public.llm_spend (
    day date not null,
    feature text not null,                  -- chat | ai_recommendations | research | other
    model text not null,
    calls integer not null default 0,
    input_tokens bigint not null default 0,
    output_tokens bigint not null default 0,
    cost_usd numeric(12, 6) not null default 0,
    unpriced_calls integer not null default 0,   -- calls to a model with no price in settings.yaml tracing.prices
    primary key (day, feature, model)
);

-- Only the server (SUPABASE_DB_URL) reads and writes them; no policies, so browsers can't.
alter table public.app_flags enable row level security;
alter table public.announcements enable row level security;
alter table public.llm_spend enable row level security;
