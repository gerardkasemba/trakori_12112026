-- Stripe keys for the TraKoRi admin. The service role is the only reader.
-- Anon and signed-in users cannot select this table.

create table public.stripe_settings (
  id integer primary key check (id = 1),
  secret_key text not null default '' check (char_length(secret_key) <= 500),
  webhook_secret text not null default '' check (char_length(webhook_secret) <= 500),
  mode text not null default '' check (mode in ('', 'test', 'live')),
  account_id text not null default '' check (char_length(account_id) <= 80),
  updated_at timestamptz not null default now()
);

insert into public.stripe_settings (id) values (1);

alter table public.stripe_settings enable row level security;

revoke all on public.stripe_settings from anon, authenticated;
grant select, insert, update, delete on public.stripe_settings to service_role;
