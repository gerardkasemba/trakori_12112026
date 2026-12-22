-- Office accounts read only their own plan, license and payments.
-- Run after supabase_stub.sql and the migrations, with ON_ERROR_STOP.
\set ON_ERROR_STOP 1

insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-0000000000a1', 'office-a@example.test'),
  ('00000000-0000-0000-0000-0000000000a2', 'office-b@example.test'),
  ('00000000-0000-0000-0000-00000000000c', 'admin@trakori.test')
on conflict (id) do nothing;

insert into public.platform_admins (user_id) values ('00000000-0000-0000-0000-00000000000c')
on conflict (user_id) do nothing;

insert into public.office_accounts (id, user_id, company_name, email) values
  ('30000000-0000-0000-0000-00000000000a', '00000000-0000-0000-0000-0000000000a1', 'Smith Dental', 'office-a@example.test'),
  ('30000000-0000-0000-0000-00000000000b', '00000000-0000-0000-0000-0000000000a2', 'Other Office', 'office-b@example.test');

insert into public.licenses (office_id, plan_name, billing, valid_until, company_name) values
  ('30000000-0000-0000-0000-00000000000a', 'Office', 'monthly', '2027-01-25', 'Smith Dental'),
  ('30000000-0000-0000-0000-00000000000b', 'Starter', 'monthly', '2027-01-25', 'Other Office');

set role authenticated;
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-0000000000a1', false);

do $$ begin
  if (select count(*) from public.office_accounts) <> 1 then
    raise exception 'office A should see only its own account';
  end if;
  if (select count(*) from public.licenses) <> 1 then
    raise exception 'office A should see only its own license';
  end if;
  if (select count(*) from public.plans where slug = 'office') <> 1 then
    raise exception 'the Office plan should be visible';
  end if;
end $$;

do $$ begin
  begin
    insert into public.licenses (office_id, plan_name, billing, valid_until, company_name)
      values ('30000000-0000-0000-0000-00000000000a', 'Office', 'monthly', '2027-01-25', 'Smith Dental');
    raise exception 'an office inserted a license';
  exception when insufficient_privilege then null;
  end;
  begin
    perform 1 from public.trials;
    raise exception 'an office read the trial table';
  exception when insufficient_privilege then null;
  end;
end $$;

set role anon;
select set_config('request.jwt.claim.sub', '', false);
do $$ begin
  if (select count(*) from public.plans where visible) < 1 then
    raise exception 'the pricing page should be able to read visible plans';
  end if;
  begin
    perform 1 from public.office_accounts;
    raise exception 'a visitor read office accounts';
  exception when insufficient_privilege then null;
  end;
end $$;

reset role;
