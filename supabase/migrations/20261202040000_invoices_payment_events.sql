-- Payments (campusyamu.billing; PayHere first). Nothing here holds card details: checkout happens on PayHere's own
-- page, and only PayHere's ids and the amounts come back.
--   invoices        every order and payment: the first checkout (kind 'first') and each renewal ('renewal'), with
--                   its status (pending, paid, failed, canceled, refunded, chargeback) and the gateway's ids. Kept when
--                   a student deletes their account (user_id becomes null): they are financial records.
--   payment_events  each payment notification from the gateway, once (the primary key is built from the gateway's
--                   payment id, message type and status), so a notification sent again changes nothing.
-- A subscription canceled through the gateway keeps its plan until its period end (an admin's cancel ends it at
-- once); see campusyamu.memory.store LIVE_SQL.
-- Run after 20261202030000_site_flags_announcements_spend.sql.
-- Apply: Supabase dashboard -> SQL Editor -> paste and run.

create table if not exists public.invoices (
    id text primary key,                    -- our order id, sent to the gateway (renewals: <order id>-<payment id>)
    user_id uuid references auth.users (id) on delete set null,
    plan_id text not null references public.plans (id),
    amount numeric(12, 2) not null,
    currency text not null,                 -- LKR | USD
    status text not null check (status in ('pending', 'paid', 'failed', 'canceled', 'refunded', 'chargeback')),
    kind text not null check (kind in ('first', 'renewal')),
    gateway text not null,                  -- payhere
    gateway_payment_id text,
    gateway_sub_id text,                    -- the gateway's subscription id (recurring payments)
    period_end timestamptz,                 -- what this payment paid up to
    note text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    paid_at timestamptz
);
create index if not exists invoices_user on public.invoices (user_id);
create index if not exists invoices_status on public.invoices (status, created_at);

create table if not exists public.payment_events (
    id text primary key,                    -- gateway:payment id:message type:status code (or a hash of the payload)
    gateway text not null,
    order_id text,
    payment_id text,
    message_type text,
    status_code text,
    payload_hash text not null,             -- sha256 of the notification (the payload itself is not kept)
    outcome text,                           -- what was done with it, in words
    received_at timestamptz not null default now(),
    processed_at timestamptz
);
create index if not exists payment_events_order on public.payment_events (order_id);

create index if not exists subscriptions_gateway on public.subscriptions (gateway, gateway_sub_id);

-- Only the server (SUPABASE_DB_URL) reads and writes them; no policies, so browsers can't.
alter table public.invoices enable row level security;
alter table public.payment_events enable row level security;
