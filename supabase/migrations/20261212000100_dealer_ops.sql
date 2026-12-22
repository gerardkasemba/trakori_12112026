-- Alerts, toner shipments, meter billing, notification routes and team roles.
-- Apply this in the Supabase SQL editor on a database that already has the first migration.

-- ---------------------------------------------------------------------------
-- Dealer settings and who is on the team
-- ---------------------------------------------------------------------------

alter table public.dealers
  add column if not exists supply_ship_days integer not null default 14
  check (supply_ship_days between 1 and 90);

alter table public.clients
  add column if not exists billing_day smallint not null default 1
  check (billing_day between 1 and 28);

alter table public.dealer_members
  add column if not exists email text not null default '';

alter table public.copiers
  add column if not exists black_pages bigint,
  add column if not exists color_pages bigint;

alter table public.copier_readings
  add column if not exists black_pages bigint,
  add column if not exists color_pages bigint;

-- ---------------------------------------------------------------------------
-- Role helpers. Owner bills and invites. Staff edits clients. Technician does not.
-- ---------------------------------------------------------------------------

create or replace function public.is_dealer_owner(target uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.dealer_members m
    join public.dealers d on d.id = m.dealer_id
    where m.dealer_id = target
      and m.user_id = (select auth.uid())
      and m.role = 'owner'
      and d.status = 'active'
  );
$$;

create or replace function public.is_dealer_editor(target uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.dealer_members m
    join public.dealers d on d.id = m.dealer_id
    where m.dealer_id = target
      and m.user_id = (select auth.uid())
      and m.role in ('owner', 'staff')
      and d.status = 'active'
  );
$$;

-- Service-role writes (host API, invites) skip these checks. Signed-in dealers do not.
create or replace function public.guard_client_write() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if current_user <> 'authenticated' then
    if tg_op = 'DELETE' then return old; end if;
    return new;
  end if;
  if tg_op = 'DELETE' then
    if not public.is_dealer_owner(old.dealer_id) then
      raise exception 'only the owner can delete a client' using errcode = '42501';
    end if;
    return old;
  end if;
  if not public.is_dealer_editor(new.dealer_id) then
    raise exception 'this role cannot change clients' using errcode = '42501';
  end if;
  if tg_op = 'UPDATE' and new.billing_day is distinct from old.billing_day
     and not public.is_dealer_owner(new.dealer_id) then
    raise exception 'only the owner can change the billing day' using errcode = '42501';
  end if;
  return new;
end;
$$;

drop trigger if exists clients_guard on public.clients;
create trigger clients_guard before insert or update or delete on public.clients
  for each row execute function public.guard_client_write();

drop policy if exists clients_insert on public.clients;
drop policy if exists clients_update on public.clients;
drop policy if exists clients_delete on public.clients;
create policy clients_insert on public.clients for insert to authenticated
  with check (public.is_dealer_editor(dealer_id));
create policy clients_update on public.clients for update to authenticated
  using (public.is_dealer_editor(dealer_id))
  with check (public.is_dealer_editor(dealer_id));
create policy clients_delete on public.clients for delete to authenticated
  using (public.is_dealer_owner(dealer_id));

grant update (billing_day) on public.clients to authenticated;

-- ---------------------------------------------------------------------------
-- Alerts. One open row per problem. It closes when the copier stops reporting it.
-- ---------------------------------------------------------------------------

create table if not exists public.alerts (
  id uuid primary key default gen_random_uuid(),
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  client_id uuid not null references public.clients (id) on delete cascade,
  copier_id uuid references public.copiers (id) on delete cascade,
  host_id uuid references public.hosts (id) on delete cascade,
  kind text not null check (kind in ('down', 'jam', 'service_code', 'toner', 'offline')),
  fingerprint text not null check (char_length(fingerprint) between 1 and 200),
  title text not null check (char_length(title) between 1 and 200),
  detail text not null default '' check (char_length(detail) <= 400),
  urgency smallint not null default 2 check (urgency between 1 and 5),
  opened_at timestamptz not null default now(),
  acknowledged_at timestamptz,
  acknowledged_by uuid references auth.users (id) on delete set null,
  snoozed_until timestamptz,
  assigned_to uuid references auth.users (id) on delete set null,
  closed_at timestamptz
);
create index if not exists alerts_dealer_open_idx on public.alerts (dealer_id, urgency, opened_at desc)
  where closed_at is null;
create unique index if not exists alerts_one_open_problem on public.alerts (fingerprint)
  where closed_at is null;

create or replace function public.guard_alert_update() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if current_user <> 'authenticated' then
    return new;
  end if;
  if new.acknowledged_at is distinct from old.acknowledged_at then
    new.acknowledged_by := (select auth.uid());
  end if;
  if new.assigned_to is not null and not exists (
    select 1 from public.dealer_members m
    where m.dealer_id = new.dealer_id and m.user_id = new.assigned_to
  ) then
    raise exception 'assign the alert to someone on this dealer team' using errcode = '42501';
  end if;
  -- Dealers can acknowledge, snooze and assign. They cannot rewrite the problem.
  new.dealer_id := old.dealer_id;
  new.client_id := old.client_id;
  new.copier_id := old.copier_id;
  new.host_id := old.host_id;
  new.kind := old.kind;
  new.fingerprint := old.fingerprint;
  new.title := old.title;
  new.detail := old.detail;
  new.urgency := old.urgency;
  new.opened_at := old.opened_at;
  new.closed_at := old.closed_at;
  return new;
end;
$$;

drop trigger if exists alerts_guard on public.alerts;
create trigger alerts_guard before update on public.alerts
  for each row execute function public.guard_alert_update();

alter table public.alerts enable row level security;
revoke all on public.alerts from anon, authenticated;
grant select on public.alerts to authenticated;
grant update (acknowledged_at, acknowledged_by, snoozed_until, assigned_to) on public.alerts to authenticated;

drop policy if exists alerts_select on public.alerts;
drop policy if exists alerts_update on public.alerts;
create policy alerts_select on public.alerts for select to authenticated
  using (public.is_dealer_member(dealer_id));
create policy alerts_update on public.alerts for update to authenticated
  using (public.is_active_dealer_member(dealer_id))
  with check (public.is_active_dealer_member(dealer_id));

-- ---------------------------------------------------------------------------
-- Who is told, and which message was already sent for this open alert.
-- ---------------------------------------------------------------------------

create table if not exists public.notification_routes (
  id uuid primary key default gen_random_uuid(),
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  email text not null default '' check (char_length(email) <= 254),
  phone text not null default '' check (char_length(phone) <= 40),
  kinds text[] not null default '{down,jam,service_code,toner,offline}',
  daily_summary boolean not null default false,
  created_at timestamptz not null default now(),
  constraint notification_routes_destination check (email <> '' or phone <> ''),
  constraint notification_routes_kinds_ok check (
    kinds <@ array['down', 'jam', 'service_code', 'toner', 'offline']::text[] and cardinality(kinds) > 0
  )
);

create table if not exists public.notification_sends (
  id bigint generated always as identity primary key,
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  alert_id uuid references public.alerts (id) on delete cascade,
  fingerprint text not null,
  channel text not null check (channel in ('email', 'sms')),
  destination text not null,
  sent_at timestamptz not null default now()
);
create unique index if not exists notification_sends_once
  on public.notification_sends (alert_id, channel, destination)
  where alert_id is not null;
create unique index if not exists notification_sends_summary_once
  on public.notification_sends (fingerprint, channel, destination)
  where alert_id is null;

alter table public.notification_routes enable row level security;
alter table public.notification_sends enable row level security;
revoke all on public.notification_routes from anon, authenticated;
revoke all on public.notification_sends from anon, authenticated;
grant select, insert, update, delete on public.notification_routes to authenticated;

drop policy if exists routes_all on public.notification_routes;
create policy routes_all on public.notification_routes for all to authenticated
  using (public.is_dealer_owner(dealer_id))
  with check (public.is_dealer_owner(dealer_id));

-- ---------------------------------------------------------------------------
-- Toner the dealer has marked shipped. Hidden until the level jumps back up.
-- ---------------------------------------------------------------------------

create table if not exists public.supply_shipments (
  id uuid primary key default gen_random_uuid(),
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  client_id uuid not null references public.clients (id) on delete cascade,
  copier_id uuid not null references public.copiers (id) on delete cascade,
  supply_key text not null check (char_length(supply_key) between 1 and 60),
  color_label text not null check (char_length(color_label) between 1 and 60),
  level_at_ship integer,
  shipped_at timestamptz not null default now(),
  shipped_by uuid references auth.users (id) on delete set null,
  cleared_at timestamptz
);
create unique index if not exists supply_shipments_open
  on public.supply_shipments (copier_id, supply_key)
  where cleared_at is null;

alter table public.supply_shipments enable row level security;
revoke all on public.supply_shipments from anon, authenticated;
grant select, insert, update on public.supply_shipments to authenticated;

drop policy if exists shipments_select on public.supply_shipments;
drop policy if exists shipments_insert on public.supply_shipments;
drop policy if exists shipments_update on public.supply_shipments;
create policy shipments_select on public.supply_shipments for select to authenticated
  using (public.is_dealer_editor(dealer_id));
create policy shipments_insert on public.supply_shipments for insert to authenticated
  with check (public.is_dealer_editor(dealer_id));
create policy shipments_update on public.supply_shipments for update to authenticated
  using (public.is_dealer_editor(dealer_id))
  with check (public.is_dealer_editor(dealer_id));

-- ---------------------------------------------------------------------------
-- One saved meter reading per copier per billing day.
-- ---------------------------------------------------------------------------

create table if not exists public.meter_snapshots (
  id uuid primary key default gen_random_uuid(),
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  client_id uuid not null references public.clients (id) on delete cascade,
  copier_id uuid not null references public.copiers (id) on delete cascade,
  period_date date not null,
  black_pages bigint,
  color_pages bigint,
  total_pages bigint,
  read_at timestamptz,
  estimated boolean not null default false,
  unique (copier_id, period_date)
);

alter table public.meter_snapshots enable row level security;
revoke all on public.meter_snapshots from anon, authenticated;
grant select on public.meter_snapshots to authenticated;

drop policy if exists snapshots_select on public.meter_snapshots;
create policy snapshots_select on public.meter_snapshots for select to authenticated
  using (public.is_dealer_owner(dealer_id));

-- ---------------------------------------------------------------------------
-- Invites. Claimed when that person signs in.
-- ---------------------------------------------------------------------------

create table if not exists public.dealer_invites (
  id uuid primary key default gen_random_uuid(),
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  email text not null check (char_length(email) between 3 and 254),
  role public.member_role not null,
  invited_by uuid references auth.users (id) on delete set null,
  created_at timestamptz not null default now(),
  accepted_at timestamptz,
  unique (dealer_id, email)
);

alter table public.dealer_invites enable row level security;
revoke all on public.dealer_invites from anon, authenticated;
grant select on public.dealer_invites to authenticated;

drop policy if exists invites_select on public.dealer_invites;
create policy invites_select on public.dealer_invites for select to authenticated
  using (public.is_dealer_owner(dealer_id));

-- ---------------------------------------------------------------------------
-- Store black and color counts when the host sends them.
-- ---------------------------------------------------------------------------

create or replace function public.host_check_in(
  p_token_hash text,
  p_ip text,
  p_host jsonb,
  p_copiers jsonb
) returns table (
  ok boolean,
  reason text,
  client_name text,
  dealer_name text,
  copier_limit integer,
  copier_count integer
)
language plpgsql security definer set search_path = '' as $$
#variable_conflict use_column
declare
  v_host public.hosts%rowtype;
  v_client public.clients%rowtype;
  v_dealer public.dealers%rowtype;
  v_item jsonb;
  v_copier uuid;
  v_count integer := 0;
  v_read_at timestamptz;
  v_total bigint;
  v_black bigint;
  v_color bigint;
  v_alerts integer;
  v_act boolean;
begin
  select h.* into v_host from public.host_tokens t
    join public.hosts h on h.id = t.host_id
    where t.token_hash = p_token_hash;
  if not found then
    return query select false, 'unknown_host', null::text, null::text, null::integer, null::integer;
    return;
  end if;
  if v_host.revoked_at is not null then
    return query select false, 'revoked', null::text, null::text, null::integer, null::integer;
    return;
  end if;

  select * into v_client from public.clients where id = v_host.client_id;
  select * into v_dealer from public.dealers where id = v_client.dealer_id;
  if v_dealer.status <> 'active' then
    return query select false, 'dealer_suspended', v_client.business_name, v_dealer.company_name,
      v_client.copier_limit, null::integer;
    return;
  end if;
  if v_client.status = 'paused' then
    update public.hosts set last_seen_at = now() where id = v_host.id;
    return query select false, 'paused', v_client.business_name, v_dealer.company_name,
      v_client.copier_limit, null::integer;
    return;
  end if;

  if exists (
    select 1 from public.check_ins c
    where c.host_id = v_host.id and c.at > now() - interval '45 seconds'
  ) then
    return query select false, 'rate_limited', v_client.business_name, v_dealer.company_name,
      v_client.copier_limit, null::integer;
    return;
  end if;

  for v_item in select * from jsonb_array_elements(coalesce(p_copiers, '[]'::jsonb)) loop
    v_count := v_count + 1;
    v_total := nullif(v_item ->> 'total_pages', '')::bigint;
    v_black := nullif(v_item ->> 'black_pages', '')::bigint;
    v_color := nullif(v_item ->> 'color_pages', '')::bigint;
    v_alerts := coalesce(jsonb_array_length(coalesce(v_item -> 'monitor' -> 'alerts', '[]'::jsonb)), 0);
    v_act := coalesce((v_item ->> 'needs_action')::boolean, false);

    insert into public.copiers as c (
      client_id, host_id, local_id, serial_number, brand, model, ip_address, mac_address, share_name,
      status, total_pages, black_pages, color_pages, alert_count, needs_action, supplies, monitor, prediction,
      in_service, lease_end, last_seen_at
    ) values (
      v_client.id, v_host.id, v_item ->> 'local_id', coalesce(v_item ->> 'serial_number', ''),
      coalesce(v_item ->> 'brand', ''), coalesce(v_item ->> 'model', ''), coalesce(v_item ->> 'ip_address', ''),
      coalesce(v_item ->> 'mac_address', ''), coalesce(v_item ->> 'share_name', ''), coalesce(v_item ->> 'status', ''),
      v_total, v_black, v_color, v_alerts, v_act, coalesce(v_item -> 'supplies', '{}'::jsonb),
      coalesce(v_item -> 'monitor', '{}'::jsonb), coalesce(v_item -> 'prediction', '{}'::jsonb),
      coalesce(v_item ->> 'in_service', ''), coalesce(v_item ->> 'lease_end', ''), now()
    )
    on conflict (client_id, local_id) do update set
      host_id = excluded.host_id,
      serial_number = excluded.serial_number,
      brand = excluded.brand,
      model = excluded.model,
      ip_address = excluded.ip_address,
      mac_address = excluded.mac_address,
      share_name = excluded.share_name,
      status = excluded.status,
      total_pages = coalesce(excluded.total_pages, c.total_pages),
      black_pages = coalesce(excluded.black_pages, c.black_pages),
      color_pages = coalesce(excluded.color_pages, c.color_pages),
      alert_count = excluded.alert_count,
      needs_action = excluded.needs_action,
      supplies = excluded.supplies,
      monitor = excluded.monitor,
      prediction = excluded.prediction,
      in_service = excluded.in_service,
      lease_end = excluded.lease_end,
      last_seen_at = now()
    returning id into v_copier;

    v_read_at := null;
    if (v_item -> 'monitor' ->> 'read_at') is not null then
      begin
        v_read_at := to_timestamp((v_item -> 'monitor' ->> 'read_at')::double precision);
      exception when others then
        v_read_at := null;
      end;
    end if;
    if v_read_at is not null and (v_read_at < timestamptz '2010-01-01' or v_read_at > now() + interval '1 day') then
      v_read_at := null;
    end if;
    if v_read_at is not null and (
      select count(*) from public.copier_readings
      where copier_id = v_copier
        and read_at >= date_trunc('day', v_read_at)
        and read_at < date_trunc('day', v_read_at) + interval '1 day'
    ) < 8 then
      insert into public.copier_readings (
        copier_id, read_at, total_pages, black_pages, color_pages, status, meters, supplies, alerts
      ) values (
        v_copier, v_read_at, v_total, v_black, v_color, coalesce(v_item ->> 'status', ''),
        coalesce(v_item -> 'monitor' -> 'meters', '[]'::jsonb),
        coalesce(v_item -> 'supplies', '{}'::jsonb),
        coalesce(v_item -> 'monitor' -> 'alerts', '[]'::jsonb)
      )
      on conflict (copier_id, read_at) do nothing;
    end if;
  end loop;

  if coalesce(p_host ->> 'complete', '') = 'true' then
    delete from public.copiers
    where copiers.client_id = v_client.id
      and local_id not in (
        select item ->> 'local_id'
        from jsonb_array_elements(coalesce(p_copiers, '[]'::jsonb)) as item
      );
  end if;

  update public.hosts set
    last_seen_at = now(),
    last_ip = left(coalesce(p_ip, ''), 64),
    computer_name = left(coalesce(p_host ->> 'computer_name', computer_name), 120),
    host_version = left(coalesce(p_host ->> 'version', host_version), 40),
    platform = left(coalesce(p_host ->> 'platform', platform), 40),
    copier_count = v_count,
    over_limit = v_count > v_client.copier_limit
  where id = v_host.id;

  insert into public.check_ins (host_id, client_id, copier_count) values (v_host.id, v_client.id, v_count);

  return query select true, null::text, v_client.business_name, v_dealer.company_name, v_client.copier_limit, v_count;
end;
$$;

grant select, insert, update, delete on public.alerts, public.notification_routes, public.notification_sends,
  public.supply_shipments, public.meter_snapshots, public.dealer_invites to service_role;
grant usage, select on all sequences in schema public to service_role;
