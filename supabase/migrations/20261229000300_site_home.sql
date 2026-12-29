-- Which homepage localhost:3000 shows, the download links behind each button,
-- and Field Tool update notices. The current office homepage stays the default.
-- Run this in the Supabase SQL editor.

alter table public.platform_settings
  add column if not exists homepage text not null default 'office';

alter table public.platform_settings
  drop constraint if exists platform_settings_homepage_check;

alter table public.platform_settings
  add constraint platform_settings_homepage_check
  check (homepage in ('office', 'field'));

alter table public.platform_settings
  add column if not exists download_office_windows text not null default ''
  check (char_length(download_office_windows) <= 500);

alter table public.platform_settings
  add column if not exists download_office_unix text not null default ''
  check (char_length(download_office_unix) <= 500);

alter table public.platform_settings
  add column if not exists download_field_windows text not null default ''
  check (char_length(download_field_windows) <= 500);

alter table public.platform_settings
  add column if not exists download_field_unix text not null default ''
  check (char_length(download_field_unix) <= 500);

create table if not exists public.field_notices (
  id uuid primary key default gen_random_uuid(),
  title text not null check (char_length(title) between 1 and 120),
  body text not null check (char_length(body) between 1 and 2000),
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.field_notices enable row level security;
revoke all on public.field_notices from anon, authenticated;
grant select, insert, update, delete on public.field_notices to service_role;

notify pgrst, 'reload schema';

select
  exists (
    select 1
    from information_schema.columns
    where table_schema = 'public'
      and table_name = 'platform_settings'
      and column_name = 'homepage'
  ) as platform_settings_homepage,
  exists (
    select 1
    from information_schema.tables
    where table_schema = 'public'
      and table_name = 'field_notices'
  ) as field_notices;
