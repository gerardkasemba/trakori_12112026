-- An admin can issue a valid key without a Stripe payment.
-- office_id stays empty until that company has an office account.
alter table public.licenses alter column office_id drop not null;

alter table public.licenses
  add column if not exists issued_cents integer
  check (issued_cents is null or issued_cents between 0 and 100000000);
