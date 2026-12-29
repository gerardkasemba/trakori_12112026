-- How many people downloaded TraKoRi, and which installs are running.
-- Run this in the Supabase SQL editor.

create table if not exists public.app_downloads (
  id uuid primary key default gen_random_uuid(),
  app text not null check (app in ('office', 'field')),
  platform text not null check (platform in ('windows', 'unix')),
  downloaded_at timestamptz not null default now()
);

create index if not exists app_downloads_app_idx
  on public.app_downloads (app, downloaded_at desc);

create table if not exists public.app_runs (
  id uuid primary key default gen_random_uuid(),
  app text not null check (app in ('office', 'field')),
  install_id text not null check (char_length(install_id) between 32 and 64),
  platform text not null default '' check (char_length(platform) <= 20),
  version text not null default '' check (char_length(version) <= 40),
  first_seen_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now(),
  unique (app, install_id)
);

create index if not exists app_runs_seen_idx
  on public.app_runs (app, last_seen_at desc);

alter table public.app_downloads enable row level security;
alter table public.app_runs enable row level security;
revoke all on public.app_downloads from anon, authenticated;
revoke all on public.app_runs from anon, authenticated;
grant select, insert, update, delete on public.app_downloads to service_role;
grant select, insert, update, delete on public.app_runs to service_role;

notify pgrst, 'reload schema';

select
  exists (
    select 1
    from information_schema.tables
    where table_schema = 'public'
      and table_name = 'app_downloads'
  ) as app_downloads,
  exists (
    select 1
    from information_schema.tables
    where table_schema = 'public'
      and table_name = 'app_runs'
  ) as app_runs;
