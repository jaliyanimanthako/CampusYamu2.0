-- Plans and subscriptions (campusyamu.memory.store; campusyamu.api.plans decides each student's limits).
--   plans          the catalog: Free, Plus, ... with per-day and per-month limits per paid call, and prices.
--                  Exactly one is the default (what students without a subscription get); the app creates
--                  "free" from settings.yaml `limits` the first time it needs it.
--   subscriptions  which student is on which plan until when. Manual now (an admin grants them: scholarships,
--                  testers, support); a payment gateway will add its own later (gateway, gateway_sub_id).
-- A subscription counts while it is active or trialing and its period hasn't ended, or while it is past_due within
-- the grace days (settings.yaml plans.grace_days). Otherwise the student is on the default plan; nothing is deleted.
-- Run after 20261202010000_quota_grants.sql.
-- Apply: Supabase dashboard -> SQL Editor -> paste and run.

create table if not exists public.plans (
    id text primary key,                    -- a short slug: free, plus, pro
    name text not null,
    description text,
    price_lkr integer,                      -- per billing_interval; null = free or not for sale
    price_usd numeric(10, 2),
    billing_interval text check (billing_interval in ('month', 'year')),
    limits jsonb not null,                  -- {"chat": {"day": 60, "month": 1000}, "research": {"day": 3, "month": null}}
    active boolean not null default true,   -- false: no new subscriptions; existing ones keep it
    is_default boolean not null default false,
    sort integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create unique index if not exists plans_one_default on public.plans (is_default) where is_default;

create table if not exists public.subscriptions (
    id uuid primary key,
    user_id uuid not null references auth.users (id) on delete cascade,
    plan_id text not null references public.plans (id),
    status text not null check (status in ('trialing', 'active', 'past_due', 'canceled', 'expired')),
    current_period_end timestamptz not null,
    gateway text not null default 'manual',
    gateway_sub_id text,
    note text,
    created_by text not null,               -- the admin's user id, admin-token, or the gateway
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    canceled_at timestamptz
);
create index if not exists subscriptions_user on public.subscriptions (user_id);
create index if not exists subscriptions_live on public.subscriptions (status, current_period_end);

-- Only the server (SUPABASE_DB_URL) reads and writes them; no policies, so browsers can't.
alter table public.plans enable row level security;
alter table public.subscriptions enable row level security;
