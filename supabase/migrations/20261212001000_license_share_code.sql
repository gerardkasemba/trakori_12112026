-- The short code a person types. The signed license is created when the office PC activates it.
alter table public.licenses
  add column if not exists share_code text
  check (share_code is null or share_code ~ '^[0-9ABCDEFGHJKMNPQRSTVWXYZ]{8}$');

create unique index if not exists licenses_share_code_idx
  on public.licenses (share_code)
  where share_code is not null;
