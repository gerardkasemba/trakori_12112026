-- Per-client billing. Run this in the Supabase SQL editor after the dealer operations migration.
-- Existing clients stay unbilled: an empty billing_terms object means no charge.
-- TraKoRi records who was billed and when payment was marked. It does not collect the money.

alter table public.clients
  add column if not exists billing_terms jsonb not null default '{}'::jsonb;

-- Owners set the price, the recipient, and how that client pays. Staff cannot.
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
  if tg_op = 'UPDATE' and (
       new.billing_day is distinct from old.billing_day
       or new.billing_terms is distinct from old.billing_terms
     )
     and not public.is_dealer_owner(new.dealer_id) then
    raise exception 'only the owner can change billing' using errcode = '42501';
  end if;
  return new;
end;
$$;

grant update (billing_terms) on public.clients to authenticated;

create table if not exists public.client_bills (
  id uuid primary key default gen_random_uuid(),
  dealer_id uuid not null references public.dealers (id) on delete cascade,
  client_id uuid not null references public.clients (id) on delete cascade,
  period_year smallint not null check (period_year between 2000 and 2100),
  period_month smallint not null check (period_month between 1 and 12),
  amount_cents integer check (amount_cents is null or amount_cents >= 0),
  summary text not null default '',
  status text not null default 'open' check (status in ('open', 'sent', 'paid')),
  sent_at timestamptz,
  sent_to text not null default '',
  sent_via text not null default '' check (sent_via in ('', 'email', 'manual')),
  paid_on date,
  paid_method text not null default '',
  paid_reference text not null default '',
  recorded_email text not null default '',
  receipt_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (client_id, period_year, period_month)
);

create index if not exists client_bills_dealer_period
  on public.client_bills (dealer_id, period_year, period_month);

-- The bill must belong to a client of the same dealer. A paid amount cannot be rewritten.
create or replace function public.guard_client_bill() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if current_user = 'authenticated' then
    if not public.is_dealer_owner(new.dealer_id) then
      raise exception 'only the owner can change billing' using errcode = '42501';
    end if;
    if not exists (
      select 1 from public.clients
      where clients.id = new.client_id and clients.dealer_id = new.dealer_id
    ) then
      raise exception 'that client is not in this account' using errcode = '42501';
    end if;
    if tg_op = 'UPDATE' and old.status = 'paid' and (
         new.status is distinct from old.status
         or new.amount_cents is distinct from old.amount_cents
         or new.paid_on is distinct from old.paid_on
         or new.paid_method is distinct from old.paid_method
         or new.paid_reference is distinct from old.paid_reference
       ) then
      raise exception 'a paid bill stays paid' using errcode = '42501';
    end if;
    if tg_op = 'UPDATE' and old.status = 'sent' and new.status = 'sent'
       and new.amount_cents is distinct from old.amount_cents then
      raise exception 'reopen the bill before changing the amount' using errcode = '42501';
    end if;
  end if;
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists client_bills_guard on public.client_bills;
create trigger client_bills_guard before insert or update on public.client_bills
  for each row execute function public.guard_client_bill();

alter table public.client_bills enable row level security;

drop policy if exists client_bills_select on public.client_bills;
drop policy if exists client_bills_insert on public.client_bills;
drop policy if exists client_bills_update on public.client_bills;
create policy client_bills_select on public.client_bills for select to authenticated
  using (public.is_dealer_owner(dealer_id));
create policy client_bills_insert on public.client_bills for insert to authenticated
  with check (public.is_dealer_owner(dealer_id));
create policy client_bills_update on public.client_bills for update to authenticated
  using (public.is_dealer_owner(dealer_id))
  with check (public.is_dealer_owner(dealer_id));

grant select, insert, update on public.client_bills to authenticated;
grant select, insert, update, delete on public.client_bills to service_role;
