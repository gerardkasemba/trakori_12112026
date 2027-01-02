-- Field Tool keys. The raw key is shown once. The site stores only a keyed hash.
-- Run this in the Supabase SQL editor.

create table if not exists public.field_keys (
  id uuid primary key default gen_random_uuid(),
  key_hash text not null unique,
  key_hint text not null default '' check (char_length(key_hint) <= 8),
  email text not null default '' check (char_length(email) <= 120),
  revoked_at timestamptz,
  created_at timestamptz not null default now(),
  last_used_at timestamptz
);

create index if not exists field_keys_created_idx
  on public.field_keys (created_at desc);

alter table public.field_keys enable row level security;
revoke all on public.field_keys from anon, authenticated;
grant select, insert, update, delete on public.field_keys to service_role;

notify pgrst, 'reload schema';

select
  exists (
    select 1
    from information_schema.tables
    where table_schema = 'public'
      and table_name = 'field_keys'
  ) as field_keys;
