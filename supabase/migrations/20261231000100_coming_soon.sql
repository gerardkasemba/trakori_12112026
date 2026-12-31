-- Coming Soon homepage, and the emails people leave to be notified.
-- Run this in the Supabase SQL editor.

alter table public.platform_settings
  drop constraint if exists platform_settings_homepage_check;

alter table public.platform_settings
  add constraint platform_settings_homepage_check
  check (homepage in ('office', 'field', 'coming'));

create table if not exists public.coming_soon_emails (
  id uuid primary key default gen_random_uuid(),
  email text not null check (char_length(email) between 3 and 120),
  created_at timestamptz not null default now()
);

create unique index if not exists coming_soon_emails_email_idx
  on public.coming_soon_emails (lower(email));

alter table public.coming_soon_emails enable row level security;
revoke all on public.coming_soon_emails from anon, authenticated;
grant select, insert, update, delete on public.coming_soon_emails to service_role;

notify pgrst, 'reload schema';

select
  exists (
    select 1
    from pg_constraint
    where conname = 'platform_settings_homepage_check'
  ) as homepage_check,
  exists (
    select 1
    from information_schema.tables
    where table_schema = 'public'
      and table_name = 'coming_soon_emails'
  ) as coming_soon_emails;
