-- Service tickets, client contacts, and dealer notes on copiers.
-- Run this in the Supabase SQL editor after the client billing migration.
-- Check-ins update meter fields only. These columns are not in that update, and a
-- signed-in dealer is blocked from changing anything a check-in owns.

alter table public.copiers
  add column if not exists location text not null default '',
  add column if not exists asset_tag text not null default '',
  add column if not exists installed_on date,
  add column if not exists dealer_notes text not null default '',
  add column if not exists opportunity_contacted boolean not null default false,
  add column if not exists opportunity_notes text not null default '';

create or replace function public.guard_copier_write() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if current_user <> 'authenticated' then
    return new;
  end if;
  if not public.can_see_client(old.client_id) then
    raise exception 'that copier is not in this account' using errcode = '42501';
  end if;
  if new.client_id is distinct from old.client_id
     or new.host_id is distinct from old.host_id
     or new.local_id is distinct from old.local_id
     or new.serial_number is distinct from old.serial_number
     or new.brand is distinct from old.brand
     or new.model is distinct from old.model
     or new.ip_address is distinct from old.ip_address
     or new.mac_address is distinct from old.mac_address
     or new.share_name is distinct from old.share_name
     or new.status is distinct from old.status
     or new.total_pages is distinct from old.total_pages
     or new.black_pages is distinct from old.black_pages
     or new.color_pages is distinct from old.color_pages
     or new.alert_count is distinct from old.alert_count
     or new.needs_action is distinct from old.needs_action
     or new.supplies is distinct from old.supplies
     or new.monitor is distinct from old.monitor
     or new.prediction is distinct from old.prediction
     or new.in_service is distinct from old.in_service
     or new.lease_end is distinct from old.lease_end
     or new.first_seen_at is distinct from old.first_seen_at
     or new.last_seen_at is distinct from old.last_seen_at
  then
    raise exception 'check-ins own the meter fields' using errcode = '42501';
  end if;
  return new;
end;
$$;

drop trigger if exists copiers_dealer_guard on public.copiers;
create trigger copiers_dealer_guard before update on public.copiers
  for each row execute function public.guard_copier_write();

drop policy if exists copiers_update on public.copiers;
create policy copiers_update on public.copiers for update to authenticated
  using (public.can_see_client(client_id))
  with check (public.can_see_client(client_id));

grant update (location, asset_tag, installed_on, dealer_notes, opportunity_contacted, opportunity_notes)
  on public.copiers to authenticated;

-- ---------------------------------------------------------------------------
-- Repair tickets. Page counts and alerts are copied in when the ticket opens.
-- ---------------------------------------------------------------------------

create table if not exists public.service_tickets (
  id uuid primary key default gen_random_uuid(),
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  client_id uuid not null references public.clients (id) on delete cascade,
  copier_id uuid references public.copiers (id) on delete set null,
  alert_id uuid references public.alerts (id) on delete set null,
  problem text not null check (char_length(problem) between 1 and 1000),
  status text not null default 'open' check (status in ('open', 'scheduled', 'done')),
  assigned_to uuid references auth.users (id) on delete set null,
  notes text not null default '',
  scheduled_on date,
  total_pages bigint,
  black_pages bigint,
  color_pages bigint,
  alerts_at_open jsonb not null default '[]'::jsonb,
  opened_by text not null default '',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  closed_at timestamptz
);

create index if not exists service_tickets_client_idx
  on public.service_tickets (client_id, created_at desc);
create index if not exists service_tickets_copier_idx
  on public.service_tickets (copier_id, created_at desc);

create or replace function public.guard_service_ticket() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if current_user = 'authenticated' then
    if not public.is_active_dealer_member(new.dealer_id) then
      raise exception 'that ticket is not in this account' using errcode = '42501';
    end if;
    if not exists (
      select 1 from public.clients
      where clients.id = new.client_id and clients.dealer_id = new.dealer_id
    ) then
      raise exception 'that client is not in this account' using errcode = '42501';
    end if;
    if new.copier_id is not null and not exists (
      select 1 from public.copiers
      where copiers.id = new.copier_id and copiers.client_id = new.client_id
    ) then
      raise exception 'that copier is not on this client' using errcode = '42501';
    end if;
  end if;
  new.updated_at = now();
  if new.status = 'done' and (tg_op = 'INSERT' or old.status is distinct from 'done') then
    new.closed_at = now();
  elsif new.status <> 'done' then
    new.closed_at = null;
  end if;
  return new;
end;
$$;

drop trigger if exists service_tickets_guard on public.service_tickets;
create trigger service_tickets_guard before insert or update on public.service_tickets
  for each row execute function public.guard_service_ticket();

alter table public.service_tickets enable row level security;

drop policy if exists service_tickets_select on public.service_tickets;
drop policy if exists service_tickets_insert on public.service_tickets;
drop policy if exists service_tickets_update on public.service_tickets;
create policy service_tickets_select on public.service_tickets for select to authenticated
  using (public.is_active_dealer_member(dealer_id));
create policy service_tickets_insert on public.service_tickets for insert to authenticated
  with check (public.is_active_dealer_member(dealer_id));
create policy service_tickets_update on public.service_tickets for update to authenticated
  using (public.is_active_dealer_member(dealer_id))
  with check (public.is_active_dealer_member(dealer_id));

grant select, insert, update on public.service_tickets to authenticated;
grant select, insert, update, delete on public.service_tickets to service_role;

-- ---------------------------------------------------------------------------
-- More than one person at the office. What they hear about is stored for later mail.
-- ---------------------------------------------------------------------------

create table if not exists public.client_contacts (
  id uuid primary key default gen_random_uuid(),
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  client_id uuid not null references public.clients (id) on delete cascade,
  name text not null check (char_length(name) between 1 and 120),
  email text not null default '',
  phone text not null default '',
  role text not null default 'copier' check (role in ('office', 'copier', 'billing', 'other')),
  hears_about text[] not null default '{}',
  created_at timestamptz not null default now()
);

create index if not exists client_contacts_client_idx on public.client_contacts (client_id, name);

create or replace function public.guard_client_contact() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if current_user = 'authenticated' then
    if not public.is_dealer_editor(new.dealer_id) then
      raise exception 'only the owner or staff can change contacts' using errcode = '42501';
    end if;
    if not exists (
      select 1 from public.clients
      where clients.id = new.client_id and clients.dealer_id = new.dealer_id
    ) then
      raise exception 'that client is not in this account' using errcode = '42501';
    end if;
  end if;
  return new;
end;
$$;

drop trigger if exists client_contacts_guard on public.client_contacts;
create trigger client_contacts_guard before insert or update on public.client_contacts
  for each row execute function public.guard_client_contact();

alter table public.client_contacts enable row level security;

drop policy if exists client_contacts_select on public.client_contacts;
drop policy if exists client_contacts_insert on public.client_contacts;
drop policy if exists client_contacts_update on public.client_contacts;
drop policy if exists client_contacts_delete on public.client_contacts;
create policy client_contacts_select on public.client_contacts for select to authenticated
  using (public.is_active_dealer_member(dealer_id));
create policy client_contacts_insert on public.client_contacts for insert to authenticated
  with check (public.is_dealer_editor(dealer_id));
create policy client_contacts_update on public.client_contacts for update to authenticated
  using (public.is_dealer_editor(dealer_id))
  with check (public.is_dealer_editor(dealer_id));
create policy client_contacts_delete on public.client_contacts for delete to authenticated
  using (public.is_dealer_editor(dealer_id));

grant select, insert, update, delete on public.client_contacts to authenticated;
grant select, insert, update, delete on public.client_contacts to service_role;
