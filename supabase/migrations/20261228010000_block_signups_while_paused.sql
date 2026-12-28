-- While an admin has paused sign-ups (the switch in /ctrl, app_flags "signups"), Supabase refuses to create any new
-- account: from our page, with Google, or by calling Supabase directly. Existing students sign in as usual.
-- Supabase Auth calls this function just before it creates an account ("Before User Created" hook). If the switch
-- can't be read, the sign-up goes through, so a fault here never locks students out; the student API still refuses
-- accounts made during a pause.
-- Run after 20261228000000_notifications.sql.
-- Apply: Supabase dashboard -> SQL Editor -> paste and run. THEN switch it on, or it does nothing:
--   Authentication -> Hooks -> Add hook -> Before User Created -> Postgres -> schema public,
--   function refuse_signups_while_paused.

create or replace function public.refuse_signups_while_paused(event jsonb)
returns jsonb
language plpgsql
stable
set search_path = ''
as $$
begin
    if exists (select 1 from public.app_flags where key = 'signups' and value ->> 'paused' = 'true') then
        return jsonb_build_object('error', jsonb_build_object(
            'http_code', 403,
            'message', 'New sign-ups are paused right now. Please try again later.'));
    end if;
    return '{}'::jsonb;
exception when others then
    raise warning 'refuse_signups_while_paused: % (sign-up allowed)', sqlerrm;
    return '{}'::jsonb;
end;
$$;

-- Only Supabase Auth may call it, and it may read this one switch and nothing else in the table.
revoke execute on function public.refuse_signups_while_paused(jsonb) from public, anon, authenticated;
grant usage on schema public to supabase_auth_admin;
grant execute on function public.refuse_signups_while_paused(jsonb) to supabase_auth_admin;
grant select on table public.app_flags to supabase_auth_admin;
drop policy if exists "auth reads the sign-ups switch" on public.app_flags;
create policy "auth reads the sign-ups switch" on public.app_flags
    for select to supabase_auth_admin using (key = 'signups');
