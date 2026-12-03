-- 0015: copy the display name given at sign-up into the new profile.
--
-- The sign-up form stores the name as auth user metadata (raw_user_meta_data.display_name), but
-- handle_new_user() inserted only the id, so the name never reached profiles.preferred_name.
-- The frontend now also copies it on first sign-in (Frontend/src/lib/profile-sync.ts); this makes
-- the database do it at sign-up, for users who have not signed in yet as well.
--
-- Non-destructive: replaces one trigger function, and the backfill only fills names that are
-- still NULL (a name a user saved is never overwritten).

create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  signup_name text := nullif(btrim(left(coalesce(
    new.raw_user_meta_data ->> 'display_name',
    new.raw_user_meta_data ->> 'full_name',
    new.raw_user_meta_data ->> 'name'
  ), 80)), '');
begin
  insert into public.profiles (id, preferred_name)
  values (new.id, signup_name)
  on conflict (id) do nothing;
  return new;
end;
$$;

update public.profiles p
   set preferred_name = nullif(btrim(left(coalesce(
         u.raw_user_meta_data ->> 'display_name',
         u.raw_user_meta_data ->> 'full_name',
         u.raw_user_meta_data ->> 'name'
       ), 80)), '')
  from auth.users u
 where u.id = p.id
   and p.preferred_name is null;
