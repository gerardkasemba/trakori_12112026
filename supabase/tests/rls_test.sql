-- Checks for the dealer cloud migration. Run after supabase_stub.sql and the migration.
-- Every check raises an exception when it fails, so ON_ERROR_STOP stops at the first failure.
\set ON_ERROR_STOP 1

-- Two dealers, one active and one pending, plus a TraKoRi admin.
insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-00000000000a', 'alice@dealer-a.test'),
  ('00000000-0000-0000-0000-00000000000b', 'bob@dealer-b.test'),
  ('00000000-0000-0000-0000-00000000000c', 'admin@trakori.test');
insert into public.dealers (id, company_name, contact_name, email, status) values
  ('10000000-0000-0000-0000-00000000000a', 'Dealer A', 'Alice', 'alice@dealer-a.test', 'active'),
  ('10000000-0000-0000-0000-00000000000b', 'Dealer B', 'Bob', 'bob@dealer-b.test', 'pending');
insert into public.dealer_members (dealer_id, user_id, role) values
  ('10000000-0000-0000-0000-00000000000a', '00000000-0000-0000-0000-00000000000a', 'owner'),
  ('10000000-0000-0000-0000-00000000000b', '00000000-0000-0000-0000-00000000000b', 'owner');
insert into public.platform_admins (user_id) values ('00000000-0000-0000-0000-00000000000c');

-- ---------------------------------------------------------------- dealer A
set role authenticated;
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-00000000000a', false);

insert into public.clients (dealer_id, business_name, copier_limit)
  values ('10000000-0000-0000-0000-00000000000a', 'Smith Dental', 2);
-- Give the new client a fixed id so later checks can name it.
reset role;
update public.clients set id = '20000000-0000-0000-0000-00000000000a' where business_name = 'Smith Dental';
set role authenticated;

do $$ begin
  if (select count(*) from public.dealers) <> 1 then raise exception 'dealer A should see only its own dealer'; end if;
  if (select count(*) from public.clients) <> 1 then raise exception 'dealer A should see its one client'; end if;
end $$;

-- Dealer A cannot create a client for dealer B.
do $$ begin
  begin
    insert into public.clients (dealer_id, business_name) values ('10000000-0000-0000-0000-00000000000b', 'Stolen');
    raise exception 'dealer A inserted a client for dealer B';
  exception when insufficient_privilege then null;
  end;
end $$;

-- Dealer A cannot set access-code fields itself.
do $$ begin
  begin
    update public.clients set access_code_hint = 'XXXX' where id = '20000000-0000-0000-0000-00000000000a';
    raise exception 'dealer A changed access_code_hint';
  exception when insufficient_privilege then null;
  end;
end $$;

-- Dealer A cannot approve itself.
do $$ begin
  begin
    update public.dealers set status = 'active' where id = '10000000-0000-0000-0000-00000000000a';
    raise exception 'dealer A updated the dealers table';
  exception when insufficient_privilege then null;
  end;
end $$;

-- Secret tables are closed.
do $$ begin
  begin
    perform 1 from public.client_access_codes;
    raise exception 'dealer A read client_access_codes';
  exception when insufficient_privilege then null;
  end;
  begin
    perform 1 from public.host_tokens;
    raise exception 'dealer A read host_tokens';
  exception when insufficient_privilege then null;
  end;
end $$;

-- Dealer A cannot call the host functions.
do $$ begin
  begin
    perform * from public.pair_host('x', 'y', '', '', '', '');
    raise exception 'dealer A called pair_host';
  exception when insufficient_privilege then null;
  end;
end $$;

-- ---------------------------------------------------------------- dealer B (pending)
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-00000000000b', false);
do $$ begin
  if (select count(*) from public.clients) <> 0 then raise exception 'dealer B sees dealer A clients'; end if;
  begin
    insert into public.clients (dealer_id, business_name) values ('10000000-0000-0000-0000-00000000000b', 'Too early');
    raise exception 'pending dealer B created a client';
  exception when insufficient_privilege then null;
  end;
end $$;

-- ---------------------------------------------------------------- anonymous visitor
reset role;
set role anon;
do $$ begin
  begin
    perform 1 from public.clients;
    raise exception 'anon read clients';
  exception when insufficient_privilege then null;
  end;
end $$;

-- ---------------------------------------------------------------- the host API (service role)
reset role;
set role service_role;

insert into public.client_access_codes (client_id, code_hash, expires_at)
  values ('20000000-0000-0000-0000-00000000000a', 'code-hash-1', now() + interval '30 days');

do $$
declare r record;
begin
  select * into r from public.pair_host('wrong', 'token-1', 'FRONT-DESK', '2.0', 'windows', '203.0.113.5');
  if r.ok or r.reason <> 'unknown_code' then raise exception 'wrong code was accepted: %', r; end if;

  select * into r from public.pair_host('code-hash-1', 'token-1', 'FRONT-DESK', '2.0', 'windows', '203.0.113.5');
  if not r.ok or r.client_name <> 'Smith Dental' or r.dealer_name <> 'Dealer A' then
    raise exception 'pairing failed: %', r;
  end if;

  -- The code works once.
  select * into r from public.pair_host('code-hash-1', 'token-2', 'OTHER', '2.0', 'windows', '');
  if r.ok then raise exception 'the access code worked twice'; end if;
  if (select access_code_used_at is null from public.clients where id = '20000000-0000-0000-0000-00000000000a') then
    raise exception 'access_code_used_at was not set';
  end if;
end $$;

do $$
declare r record;
begin
  select * into r from public.host_check_in('token-1', '203.0.113.5',
    '{"computer_name": "FRONT-DESK", "version": "2.1", "platform": "windows"}',
    '[{"local_id": "p1", "serial_number": "CN123", "brand": "HP", "model": "E87740", "status": "Ready",
       "total_pages": 120000, "needs_action": true,
       "supplies": {"black_toner": 12},
       "monitor": {"read_at": 1796900000, "meters": [{"label": "Total", "pages": 120000}],
                   "alerts": [{"severity": "warning", "text": "Tray 2 empty"}]},
       "prediction": {"toner": [{"text": "Black toner about 6 days", "act": true}]}},
      {"local_id": "p2", "serial_number": "R9", "brand": "Ricoh", "model": "IM C6010",
       "monitor": {"read_at": 1796900000}},
      {"local_id": "p3", "brand": "Kyocera", "model": "2552ci", "monitor": {}}]');
  if not r.ok or r.copier_count <> 3 then raise exception 'check-in failed: %', r; end if;
  if (select count(*) from public.copiers) <> 3 then raise exception 'copiers not stored'; end if;
  if (select count(*) from public.copier_readings) <> 2 then raise exception 'expected 2 readings'; end if;
  if not (select over_limit from public.hosts where computer_name = 'FRONT-DESK' and revoked_at is null) then
    raise exception '3 copiers on a 2-copier client should be over the limit';
  end if;

  -- The same reading again does not add a row. Backdate so the rate limit does not skip it.
  update public.check_ins set at = now() - interval '2 minutes' where host_id in (
    select id from public.hosts where revoked_at is null
  );
  perform * from public.host_check_in('token-1', '', '{}',
    '[{"local_id": "p1", "monitor": {"read_at": 1796900000}}]');
  if (select count(*) from public.copier_readings) <> 2 then raise exception 'duplicate reading stored'; end if;

  select * into r from public.host_check_in('token-1', '', '{}', '[]');
  if r.ok or r.reason <> 'rate_limited' then raise exception 'a second check-in was accepted: %', r; end if;
  if (select count(*) from public.copier_readings) <> 2 then raise exception 'a rate-limited check-in stored a reading'; end if;

  select * into r from public.host_check_in('no-such-token', '', '{}', '[]');
  if r.ok or r.reason <> 'unknown_host' then raise exception 'unknown token accepted'; end if;
end $$;

-- Dealer A now sees the copiers; dealer B does not.
reset role;
set role authenticated;
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-00000000000a', false);
do $$ begin
  if (select count(*) from public.copiers) <> 3 then raise exception 'dealer A cannot see its copiers'; end if;
  if (select count(*) from public.copier_readings) <> 2 then raise exception 'dealer A cannot see readings'; end if;
  if (select count(*) from public.hosts) <> 1 then raise exception 'dealer A cannot see its host'; end if;
end $$;
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-00000000000b', false);
do $$ begin
  if (select count(*) from public.copiers) <> 0 then raise exception 'dealer B sees dealer A copiers'; end if;
  if (select count(*) from public.hosts) <> 0 then raise exception 'dealer B sees dealer A hosts'; end if;
end $$;

-- The admin sees every dealer.
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-00000000000c', false);
do $$ begin
  if (select count(*) from public.dealers) <> 2 then raise exception 'admin should see both dealers'; end if;
end $$;

-- A paused client stores nothing new.
reset role;
update public.clients set status = 'paused' where id = '20000000-0000-0000-0000-00000000000a';
set role service_role;
do $$
declare r record;
begin
  select * into r from public.host_check_in('token-1', '', '{}',
    '[{"local_id": "p9", "monitor": {"read_at": 1796999999}}]');
  if r.ok or r.reason <> 'paused' then raise exception 'paused client was accepted: %', r; end if;
  if (select count(*) from public.copiers) <> 3 then raise exception 'paused client stored a copier'; end if;
end $$;
reset role;
update public.clients set status = 'active' where id = '20000000-0000-0000-0000-00000000000a';
set role service_role;

-- A dealer that is not active stores nothing, even when the client is active.
reset role;
update public.dealers set status = 'pending' where id = '10000000-0000-0000-0000-00000000000a';
set role service_role;
do $$
declare r record;
begin
  select * into r from public.host_check_in('token-1', '', '{}',
    '[{"local_id": "p8", "monitor": {"read_at": 1796901000}}]');
  if r.ok or r.reason <> 'dealer_suspended' then raise exception 'pending dealer was accepted: %', r; end if;
  if (select count(*) from public.copiers) <> 3 then raise exception 'pending dealer stored a copier'; end if;
end $$;
reset role;
update public.dealers set status = 'active' where id = '10000000-0000-0000-0000-00000000000a';
set role service_role;

-- A full report drops copiers the office no longer has.
update public.check_ins set at = now() - interval '2 minutes';
do $$
declare r record;
begin
  select * into r from public.host_check_in('token-1', '', '{"complete": true}',
    '[{"local_id": "p1", "monitor": {"read_at": 1796902000}}]');
  if not r.ok or r.copier_count <> 1 then raise exception 'complete check-in failed: %', r; end if;
  if (select count(*) from public.copiers) <> 1 then raise exception 'stale copiers were kept'; end if;
  if (select local_id from public.copiers) <> 'p1' then raise exception 'the wrong copier was kept'; end if;
end $$;

-- The office disconnects; the next check-in is refused.
reset role;
set role service_role;
do $$
declare r record;
begin
  if not public.host_unpair('token-1') then raise exception 'unpair failed'; end if;
  select * into r from public.host_check_in('token-1', '', '{}', '[]');
  if r.ok or r.reason <> 'revoked' then raise exception 'revoked host still checks in: %', r; end if;
end $$;

-- Staff can edit a client. A technician can see copiers, and cannot change clients.
reset role;
insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-00000000000d', 'staff@dealer-a.test'),
  ('00000000-0000-0000-0000-00000000000e', 'tech@dealer-a.test');
insert into public.dealer_members (dealer_id, user_id, role) values
  ('10000000-0000-0000-0000-00000000000a', '00000000-0000-0000-0000-00000000000d', 'staff'),
  ('10000000-0000-0000-0000-00000000000a', '00000000-0000-0000-0000-00000000000e', 'technician');

set role authenticated;
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-00000000000d', false);
update public.clients set business_name = 'Smith Dental Group' where id = '20000000-0000-0000-0000-00000000000a';
do $$ begin
  if (select business_name from public.clients where id = '20000000-0000-0000-0000-00000000000a') <> 'Smith Dental Group' then
    raise exception 'staff could not rename a client';
  end if;
  begin
    update public.clients set billing_day = 15 where id = '20000000-0000-0000-0000-00000000000a';
    raise exception 'staff changed the billing day';
  exception when insufficient_privilege then null;
  end;
end $$;
delete from public.clients where id = '20000000-0000-0000-0000-00000000000a';
do $$ begin
  if (select count(*) from public.clients where id = '20000000-0000-0000-0000-00000000000a') <> 1 then
    raise exception 'staff deleted a client';
  end if;
end $$;

select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-00000000000e', false);
do $$ begin
  if (select count(*) from public.copiers) <> 1 then raise exception 'technician cannot see the copier'; end if;
  begin
    insert into public.clients (dealer_id, business_name) values ('10000000-0000-0000-0000-00000000000a', 'Tech client');
    raise exception 'technician inserted a client';
  exception when insufficient_privilege then null;
  end;
end $$;
update public.clients set business_name = 'Stolen by tech' where id = '20000000-0000-0000-0000-00000000000a';
do $$ begin
  if (select business_name from public.clients where id = '20000000-0000-0000-0000-00000000000a') = 'Stolen by tech' then
    raise exception 'technician renamed a client';
  end if;
end $$;

reset role;
select 'ALL CHECKS PASSED' as result;
