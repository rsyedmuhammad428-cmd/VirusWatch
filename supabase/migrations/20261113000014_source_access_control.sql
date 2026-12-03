-- 0014: source-specific access control for observations.
--
-- A source whose redistribution permission is pending is 'restricted': its observations are
-- readable only by administrators (and the backend's own service connection, which bypasses RLS
-- and is never used to return data values to clients). Every other source stays 'public', so
-- approved sources keep working while one source waits for permission.
--
-- pk_nih_weekly_bulletin is restricted: NIH publishes no licence or terms (see migration 0013),
-- and written permission has been requested but not received (2026-11-13). Its data must not
-- appear in public charts, public exports, or AI/RAG answers until that permission is recorded.

alter table public.data_sources
  add column if not exists access_level text not null default 'public'
    check (access_level in ('public', 'restricted'));

update public.data_sources set access_level = 'restricted' where slug = 'pk_nih_weekly_bulletin';

-- Admin check usable inside RLS policies. SECURITY DEFINER so it can read user_roles (which has
-- no client policies); it only ever answers for the caller's own auth.uid().
create or replace function public.is_admin()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.user_roles r where r.user_id = auth.uid() and r.role = 'admin'
  );
$$;
revoke all on function public.is_admin() from public;
grant execute on function public.is_admin() to anon, authenticated, service_role;

drop policy if exists observations_public_read on public.observations;
create policy observations_public_read on public.observations
  for select to anon, authenticated
  using (
    exists (
      select 1 from public.data_sources s
       where s.id = observations.data_source_id and s.access_level = 'public'
    )
    or (select public.is_admin())
  );
