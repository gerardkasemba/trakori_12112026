-- TraKoRi dealer cloud: dealers, their clients, paired office hosts and copier readings.
--
-- Who can reach what:
--   * Dealers sign in with Supabase Auth and read only their own rows (Row Level Security).
--   * Office hosts never talk to the database. They call the Next.js API, which uses the
--     service role and the security-definer functions at the end of this file.
--   * Access-code and host-token hashes live in tables with no policies, so only the
--     service role can read them.

create extension if not exists pgcrypto with schema extensions;

-- ---------------------------------------------------------------------------
-- Types
-- ---------------------------------------------------------------------------

create type public.dealer_status as enum ('pending', 'active', 'suspended');
create type public.member_role as enum ('owner', 'staff');
create type public.client_status as enum ('active', 'paused');

-- ---------------------------------------------------------------------------
-- Tables
-- ---------------------------------------------------------------------------

create table public.dealers (
  id uuid primary key default gen_random_uuid(),
  company_name text not null check (char_length(company_name) between 2 and 120),
  contact_name text not null check (char_length(contact_name) between 2 and 120),
  email text not null check (char_length(email) between 3 and 254),
  phone text not null default '' check (char_length(phone) <= 40),
  address_line1 text not null default '' check (char_length(address_line1) <= 160),
  address_line2 text not null default '' check (char_length(address_line2) <= 160),
  city text not null default '' check (char_length(city) <= 80),
  region text not null default '' check (char_length(region) <= 80),
  postal_code text not null default '' check (char_length(postal_code) <= 20),
  country text not null default 'US' check (char_length(country) <= 60),
  website text not null default '' check (char_length(website) <= 200),
  brands text[] not null default '{}',
  copiers_under_contract integer check (copiers_under_contract is null or copiers_under_contract between 0 and 1000000),
  status public.dealer_status not null default 'pending',
  approved_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.dealer_members (
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  role public.member_role not null default 'staff',
  created_at timestamptz not null default now(),
  primary key (dealer_id, user_id)
);
create index dealer_members_user_idx on public.dealer_members (user_id);

-- People at TraKoRi who approve dealers. Add rows by hand in the SQL editor.
create table public.platform_admins (
  user_id uuid primary key references auth.users (id) on delete cascade,
  created_at timestamptz not null default now()
);

create table public.clients (
  id uuid primary key default gen_random_uuid(),
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  business_name text not null check (char_length(business_name) between 2 and 160),
  contact_name text not null default '' check (char_length(contact_name) <= 120),
  email text not null default '' check (char_length(email) <= 254),
  phone text not null default '' check (char_length(phone) <= 40),
  address_line1 text not null default '' check (char_length(address_line1) <= 160),
  address_line2 text not null default '' check (char_length(address_line2) <= 160),
  city text not null default '' check (char_length(city) <= 80),
  region text not null default '' check (char_length(region) <= 80),
  postal_code text not null default '' check (char_length(postal_code) <= 20),
  country text not null default 'US' check (char_length(country) <= 60),
  contract_number text not null default '' check (char_length(contract_number) <= 80),
  copier_limit integer not null default 1 check (copier_limit between 1 and 500),
  notes text not null default '' check (char_length(notes) <= 4000),
  status public.client_status not null default 'active',
  -- Shown to the dealer. The code itself is only stored as a hash.
  access_code_hint text,
  access_code_expires_at timestamptz,
  access_code_used_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index clients_dealer_idx on public.clients (dealer_id);

-- Service role only: no policies.
create table public.client_access_codes (
  client_id uuid primary key references public.clients (id) on delete cascade,
  code_hash text not null unique,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null
);

-- One office PC running TraKoRi, paired to a client.
create table public.hosts (
  id uuid primary key default gen_random_uuid(),
  client_id uuid not null references public.clients (id) on delete cascade,
  computer_name text not null default '' check (char_length(computer_name) <= 120),
  host_version text not null default '' check (char_length(host_version) <= 40),
  platform text not null default '' check (char_length(platform) <= 40),
  last_ip text not null default '' check (char_length(last_ip) <= 64),
  copier_count integer not null default 0,
  over_limit boolean not null default false,
  paired_at timestamptz not null default now(),
  last_seen_at timestamptz,
  revoked_at timestamptz,
  revoked_reason text not null default ''
);
create index hosts_client_idx on public.hosts (client_id);
create unique index hosts_one_active_per_client on public.hosts (client_id) where revoked_at is null;

-- Service role only: no policies.
create table public.host_tokens (
  host_id uuid primary key references public.hosts (id) on delete cascade,
  token_hash text not null unique,
  created_at timestamptz not null default now()
);

create table public.copiers (
  id uuid primary key default gen_random_uuid(),
  client_id uuid not null references public.clients (id) on delete cascade,
  host_id uuid references public.hosts (id) on delete set null,
  local_id text not null check (char_length(local_id) between 1 and 120),
  serial_number text not null default '',
  brand text not null default '',
  model text not null default '',
  ip_address text not null default '',
  mac_address text not null default '',
  share_name text not null default '',
  status text not null default '',
  total_pages bigint,
  alert_count integer not null default 0,
  needs_action boolean not null default false,
  supplies jsonb not null default '{}'::jsonb,
  monitor jsonb not null default '{}'::jsonb,
  prediction jsonb not null default '{}'::jsonb,
  in_service text not null default '',
  lease_end text not null default '',
  first_seen_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now(),
  unique (client_id, local_id)
);
create index copiers_client_idx on public.copiers (client_id);

-- One row per copier reading (TraKoRi reads meters a few times a day, not every check-in).
create table public.copier_readings (
  id bigint generated always as identity primary key,
  copier_id uuid not null references public.copiers (id) on delete cascade,
  read_at timestamptz not null,
  total_pages bigint,
  status text not null default '',
  meters jsonb not null default '[]'::jsonb,
  supplies jsonb not null default '{}'::jsonb,
  alerts jsonb not null default '[]'::jsonb,
  unique (copier_id, read_at)
);
create index copier_readings_copier_idx on public.copier_readings (copier_id, read_at desc);

create table public.check_ins (
  id bigint generated always as identity primary key,
  host_id uuid not null references public.hosts (id) on delete cascade,
  client_id uuid not null references public.clients (id) on delete cascade,
  at timestamptz not null default now(),
  copier_count integer not null default 0
);
create index check_ins_client_idx on public.check_ins (client_id, at desc);

-- ---------------------------------------------------------------------------
-- updated_at
-- ---------------------------------------------------------------------------

create or replace function public.touch_updated_at() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

create trigger dealers_touch before update on public.dealers
  for each row execute function public.touch_updated_at();
create trigger clients_touch before update on public.clients
  for each row execute function public.touch_updated_at();

-- ---------------------------------------------------------------------------
-- Helpers used by the policies
-- ---------------------------------------------------------------------------

create or replace function public.is_dealer_member(target uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.dealer_members m
    where m.dealer_id = target and m.user_id = (select auth.uid())
  );
$$;

create or replace function public.is_active_dealer_member(target uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.dealer_members m
    join public.dealers d on d.id = m.dealer_id
    where m.dealer_id = target and m.user_id = (select auth.uid()) and d.status = 'active'
  );
$$;

create or replace function public.can_see_client(target uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.clients c
    join public.dealer_members m on m.dealer_id = c.dealer_id
    where c.id = target and m.user_id = (select auth.uid())
  );
$$;

create or replace function public.is_platform_admin() returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.platform_admins a where a.user_id = (select auth.uid()));
$$;

-- ---------------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------------

alter table public.dealers enable row level security;
alter table public.dealer_members enable row level security;
alter table public.platform_admins enable row level security;
alter table public.clients enable row level security;
alter table public.client_access_codes enable row level security;
alter table public.hosts enable row level security;
alter table public.host_tokens enable row level security;
alter table public.copiers enable row level security;
alter table public.copier_readings enable row level security;
alter table public.check_ins enable row level security;

-- Nothing is open to signed-out visitors.
revoke all on all tables in schema public from anon;

-- Dealers: members read their dealer; TraKoRi admins read all. Writes go through the server.
create policy dealers_select on public.dealers for select to authenticated
  using (public.is_dealer_member(id) or public.is_platform_admin());
revoke insert, update, delete on public.dealers from authenticated;

create policy members_select on public.dealer_members for select to authenticated
  using (user_id = (select auth.uid()) or public.is_dealer_member(dealer_id));
revoke insert, update, delete on public.dealer_members from authenticated;

create policy admins_select_self on public.platform_admins for select to authenticated
  using (user_id = (select auth.uid()));
revoke insert, update, delete on public.platform_admins from authenticated;

-- Clients: an active dealer's members manage their own clients.
create policy clients_select on public.clients for select to authenticated
  using (public.is_dealer_member(dealer_id));
create policy clients_insert on public.clients for insert to authenticated
  with check (public.is_active_dealer_member(dealer_id));
create policy clients_update on public.clients for update to authenticated
  using (public.is_active_dealer_member(dealer_id))
  with check (public.is_active_dealer_member(dealer_id));
create policy clients_delete on public.clients for delete to authenticated
  using (public.is_active_dealer_member(dealer_id));

-- Dealers may write business fields only. Access-code fields are set by the server.
revoke insert, update on public.clients from authenticated;
grant insert (dealer_id, business_name, contact_name, email, phone, address_line1, address_line2,
              city, region, postal_code, country, contract_number, copier_limit, notes, status)
  on public.clients to authenticated;
grant update (business_name, contact_name, email, phone, address_line1, address_line2,
              city, region, postal_code, country, contract_number, copier_limit, notes, status)
  on public.clients to authenticated;

-- Secrets: no policies at all, and no grants.
revoke all on public.client_access_codes from authenticated;
revoke all on public.host_tokens from authenticated;

-- Hosts, copiers, readings and check-ins are written by the host API only.
create policy hosts_select on public.hosts for select to authenticated
  using (public.can_see_client(client_id));
revoke insert, update, delete on public.hosts from authenticated;

create policy copiers_select on public.copiers for select to authenticated
  using (public.can_see_client(client_id));
revoke insert, update, delete on public.copiers from authenticated;

create policy readings_select on public.copier_readings for select to authenticated
  using (exists (
    select 1 from public.copiers c where c.id = copier_id and public.can_see_client(c.client_id)
  ));
revoke insert, update, delete on public.copier_readings from authenticated;

create policy check_ins_select on public.check_ins for select to authenticated
  using (public.can_see_client(client_id));
revoke insert, update, delete on public.check_ins from authenticated;

-- New Supabase projects do not grant table rights automatically. Row security still
-- limits each dealer. The server uses the service role and needs its own grants.
grant select on public.dealers, public.dealer_members, public.platform_admins, public.clients,
  public.hosts, public.copiers, public.copier_readings, public.check_ins to authenticated;
grant delete on public.clients to authenticated;
grant select, insert, update, delete on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;

-- ---------------------------------------------------------------------------
-- Host API functions (service role only)
-- ---------------------------------------------------------------------------

-- Pair an office host with a client by its one-time access code.
-- Returns one row; reason is set when pairing is refused.
create or replace function public.pair_host(
  p_code_hash text,
  p_token_hash text,
  p_computer_name text,
  p_host_version text,
  p_platform text,
  p_ip text
) returns table (
  ok boolean,
  reason text,
  host_id uuid,
  client_id uuid,
  client_name text,
  dealer_name text,
  replaced_computer text
)
language plpgsql security definer set search_path = '' as $$
#variable_conflict use_column
declare
  v_code public.client_access_codes%rowtype;
  v_client public.clients%rowtype;
  v_dealer public.dealers%rowtype;
  v_host uuid;
  v_previous text;
begin
  select * into v_code from public.client_access_codes where code_hash = p_code_hash for update;
  if not found then
    return query select false, 'unknown_code', null::uuid, null::uuid, null::text, null::text, null::text;
    return;
  end if;
  if v_code.expires_at < now() then
    return query select false, 'expired_code', null::uuid, null::uuid, null::text, null::text, null::text;
    return;
  end if;

  select * into v_client from public.clients where id = v_code.client_id;
  select * into v_dealer from public.dealers where id = v_client.dealer_id;
  if v_client.status <> 'active' or v_dealer.status <> 'active' then
    return query select false, 'not_active', null::uuid, null::uuid, null::text, null::text, null::text;
    return;
  end if;

  -- One office PC per client: a new pairing replaces the old one.
  select h.computer_name into v_previous from public.hosts h
    where h.client_id = v_client.id and h.revoked_at is null
    order by h.paired_at desc
    limit 1;
  update public.hosts set revoked_at = now(), revoked_reason = 'replaced'
    where hosts.client_id = v_client.id and revoked_at is null;

  insert into public.hosts (client_id, computer_name, host_version, platform, last_ip, last_seen_at)
    values (v_client.id, left(coalesce(p_computer_name, ''), 120), left(coalesce(p_host_version, ''), 40),
            left(coalesce(p_platform, ''), 40), left(coalesce(p_ip, ''), 64), now())
    returning id into v_host;
  insert into public.host_tokens (host_id, token_hash) values (v_host, p_token_hash);

  -- The code works once.
  delete from public.client_access_codes where client_access_codes.client_id = v_client.id;
  update public.clients set access_code_used_at = now() where id = v_client.id;

  return query select true, null::text, v_host, v_client.id, v_client.business_name, v_dealer.company_name, v_previous;
end;
$$;

-- Record one check-in. p_copiers is the validated array from the API.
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
    -- The dealer paused monitoring: note that the PC is alive, store nothing else.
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
    v_alerts := coalesce(jsonb_array_length(coalesce(v_item -> 'monitor' -> 'alerts', '[]'::jsonb)), 0);
    v_act := coalesce((v_item ->> 'needs_action')::boolean, false);

    insert into public.copiers as c (
      client_id, host_id, local_id, serial_number, brand, model, ip_address, mac_address, share_name,
      status, total_pages, alert_count, needs_action, supplies, monitor, prediction, in_service, lease_end,
      last_seen_at
    ) values (
      v_client.id, v_host.id, v_item ->> 'local_id', coalesce(v_item ->> 'serial_number', ''),
      coalesce(v_item ->> 'brand', ''), coalesce(v_item ->> 'model', ''), coalesce(v_item ->> 'ip_address', ''),
      coalesce(v_item ->> 'mac_address', ''), coalesce(v_item ->> 'share_name', ''), coalesce(v_item ->> 'status', ''),
      v_total, v_alerts, v_act, coalesce(v_item -> 'supplies', '{}'::jsonb), coalesce(v_item -> 'monitor', '{}'::jsonb),
      coalesce(v_item -> 'prediction', '{}'::jsonb), coalesce(v_item ->> 'in_service', ''),
      coalesce(v_item ->> 'lease_end', ''), now()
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
      alert_count = excluded.alert_count,
      needs_action = excluded.needs_action,
      supplies = excluded.supplies,
      monitor = excluded.monitor,
      prediction = excluded.prediction,
      in_service = excluded.in_service,
      lease_end = excluded.lease_end,
      last_seen_at = now()
    returning id into v_copier;

    -- A new reading only when the copier was actually read again, and the time is plausible.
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
      insert into public.copier_readings (copier_id, read_at, total_pages, status, meters, supplies, alerts)
        values (v_copier, v_read_at, v_total, coalesce(v_item ->> 'status', ''),
                coalesce(v_item -> 'monitor' -> 'meters', '[]'::jsonb),
                coalesce(v_item -> 'supplies', '{}'::jsonb),
                coalesce(v_item -> 'monitor' -> 'alerts', '[]'::jsonb))
        on conflict (copier_id, read_at) do nothing;
    end if;
  end loop;

  -- A full report is the office's current list. Copiers it no longer has are removed.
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

-- The office ends the connection from its own TraKoRi settings.
create or replace function public.host_unpair(p_token_hash text) returns boolean
language plpgsql security definer set search_path = '' as $$
declare
  v_host uuid;
begin
  select host_id into v_host from public.host_tokens where token_hash = p_token_hash;
  if not found then
    return false;
  end if;
  update public.hosts set revoked_at = now(), revoked_reason = 'office' where id = v_host and revoked_at is null;
  return true;
end;
$$;

-- Old check-ins are only useful for "is it connected"; keep 90 days.
create or replace function public.prune_check_ins() returns void
language sql security definer set search_path = '' as $$
  delete from public.check_ins where at < now() - interval '90 days';
  delete from public.copier_readings where read_at < now() - interval '90 days';
$$;

revoke execute on function public.pair_host(text, text, text, text, text, text) from public, anon, authenticated;
revoke execute on function public.host_check_in(text, text, jsonb, jsonb) from public, anon, authenticated;
revoke execute on function public.host_unpair(text) from public, anon, authenticated;
revoke execute on function public.prune_check_ins() from public, anon, authenticated;
grant execute on function public.pair_host(text, text, text, text, text, text) to service_role;
grant execute on function public.host_check_in(text, text, jsonb, jsonb) to service_role;
grant execute on function public.host_unpair(text) to service_role;
grant execute on function public.prune_check_ins() to service_role;
