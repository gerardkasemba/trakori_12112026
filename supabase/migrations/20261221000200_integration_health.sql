-- Integration health: one firmware profile per brand family, canary results, and drift incidents.
-- Run this in the Supabase SQL editor.

alter table public.alerts drop constraint if exists alerts_kind_check;
alter table public.alerts alter column client_id drop not null;
alter table public.alerts add constraint alerts_kind_check
  check (kind in ('down', 'jam', 'service_code', 'toner', 'offline', 'integration_drift'));
alter table public.alerts drop constraint if exists alerts_client_required;
alter table public.alerts add constraint alerts_client_required
  check (kind = 'integration_drift' or client_id is not null);

alter table public.notification_routes drop constraint if exists notification_routes_kinds_ok;
alter table public.notification_routes add constraint notification_routes_kinds_ok check (
  kinds <@ array['down', 'jam', 'service_code', 'toner', 'offline', 'integration_drift']::text[]
  and cardinality(kinds) > 0
);

create table if not exists public.firmware_profiles (
  id uuid primary key default gen_random_uuid(),
  family text not null check (char_length(family) between 1 and 40),
  firmware_version text not null check (char_length(firmware_version) between 1 and 80),
  status text not null default 'good' check (status in ('good', 'drifting', 'broken')),
  updated_at timestamptz not null default now(),
  unique (family, firmware_version)
);

create table if not exists public.health_checks (
  id uuid primary key default gen_random_uuid(),
  profile_id uuid not null references public.firmware_profiles (id) on delete cascade,
  capability text not null check (capability in ('address_read', 'address_write', 'smtp_read', 'smtp_write')),
  host_id uuid references public.hosts (id) on delete set null,
  device_ref text not null default '' check (char_length(device_ref) <= 120),
  result text not null check (result in ('pass', 'fail', 'skip')),
  detail text not null default '' check (char_length(detail) <= 400),
  ran_at timestamptz not null default now()
);
create index if not exists health_checks_profile_idx
  on public.health_checks (profile_id, capability, ran_at desc);

create table if not exists public.drift_incidents (
  id uuid primary key default gen_random_uuid(),
  profile_id uuid not null references public.firmware_profiles (id) on delete cascade,
  capability text not null check (capability in ('address_read', 'address_write', 'smtp_read', 'smtp_write')),
  opened_at timestamptz not null default now(),
  state text not null default 'open' check (state in ('open', 'fixing', 'resolved')),
  detail text not null default '' check (char_length(detail) <= 400)
);
create unique index if not exists drift_incidents_one_open
  on public.drift_incidents (profile_id, capability)
  where state <> 'resolved';

alter table public.firmware_profiles enable row level security;
alter table public.health_checks enable row level security;
alter table public.drift_incidents enable row level security;

grant select, insert, update, delete on public.firmware_profiles, public.health_checks, public.drift_incidents to service_role;
