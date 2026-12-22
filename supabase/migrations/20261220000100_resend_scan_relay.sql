-- One TraKoRi Resend account for closed-relay scan mail.
-- The API key is service-role only. Offices never see it.
-- Run this in the Supabase SQL editor.

create table if not exists public.resend_settings (
  id integer primary key check (id = 1),
  api_key text not null default '' check (char_length(api_key) <= 200),
  managed_domain text not null default 'relay.trakori.com' check (char_length(managed_domain) <= 253),
  managed_from text not null default 'scan' check (char_length(managed_from) <= 64),
  managed_domain_id text not null default '' check (char_length(managed_domain_id) <= 80),
  managed_status text not null default 'not_started' check (managed_status in ('not_started', 'pending', 'verified', 'failed')),
  managed_records jsonb not null default '[]'::jsonb,
  updated_at timestamptz not null default now()
);

insert into public.resend_settings (id) values (1)
on conflict (id) do nothing;

alter table public.resend_settings enable row level security;
revoke all on public.resend_settings from anon, authenticated;
grant select, insert, update, delete on public.resend_settings to service_role;

-- One sending identity per office PC tenant: a dealer client, a licensed office, or a trial PC.
create table if not exists public.scan_senders (
  id uuid primary key default gen_random_uuid(),
  tenant_kind text not null check (tenant_kind in ('client', 'office', 'pc')),
  tenant_id text not null check (char_length(tenant_id) between 1 and 80),
  display_name text not null default '' check (char_length(display_name) <= 160),
  reply_to text not null default '' check (char_length(reply_to) <= 254),
  send_mode text not null default 'managed' check (send_mode in ('native', 'managed')),
  domain text not null default '' check (char_length(domain) <= 253),
  resend_domain_id text not null default '' check (char_length(resend_domain_id) <= 80),
  domain_status text not null default 'not_started' check (domain_status in ('not_started', 'pending', 'verified', 'failed')),
  dns_records jsonb not null default '[]'::jsonb,
  from_address text not null default '' check (char_length(from_address) <= 254),
  verified_at timestamptz,
  pending_domain text not null default '' check (char_length(pending_domain) <= 253),
  pending_domain_id text not null default '' check (char_length(pending_domain_id) <= 80),
  pending_status text not null default 'not_started' check (pending_status in ('not_started', 'pending', 'verified', 'failed')),
  pending_records jsonb not null default '[]'::jsonb,
  updated_at timestamptz not null default now(),
  unique (tenant_kind, tenant_id)
);

alter table public.scan_senders enable row level security;
revoke all on public.scan_senders from anon, authenticated;
grant select, insert, update, delete on public.scan_senders to service_role;

-- A scan waiting to be emailed, or kept briefly for an expiring download link.
create table if not exists public.scan_deliveries (
  id uuid primary key default gen_random_uuid(),
  tenant_kind text not null check (tenant_kind in ('client', 'office', 'pc')),
  tenant_id text not null check (char_length(tenant_id) between 1 and 80),
  filename text not null check (char_length(filename) between 1 and 180),
  bytes integer not null default 0 check (bytes between 0 and 83886080),
  recipients text not null check (char_length(recipients) between 3 and 4000),
  storage_path text not null default '' check (char_length(storage_path) <= 300),
  status text not null default 'pending' check (status in ('pending', 'uploaded', 'sent', 'failed')),
  error_message text not null default '' check (char_length(error_message) <= 400),
  created_at timestamptz not null default now()
);

alter table public.scan_deliveries enable row level security;
revoke all on public.scan_deliveries from anon, authenticated;
grant select, insert, update, delete on public.scan_deliveries to service_role;

-- Who was emailed, when, and the size. The scan itself is not kept here.
create table if not exists public.scan_mail_audit (
  id uuid primary key default gen_random_uuid(),
  tenant_kind text not null check (tenant_kind in ('client', 'office', 'pc')),
  tenant_id text not null check (char_length(tenant_id) between 1 and 80),
  recipients text not null check (char_length(recipients) <= 4000),
  bytes integer not null default 0,
  send_mode text not null default 'managed',
  from_address text not null default '',
  status text not null default 'sent',
  created_at timestamptz not null default now()
);

alter table public.scan_mail_audit enable row level security;
revoke all on public.scan_mail_audit from anon, authenticated;
grant select, insert, update, delete on public.scan_mail_audit to service_role;

create table if not exists public.scan_links (
  token_hash text primary key check (char_length(token_hash) = 64),
  storage_path text not null check (char_length(storage_path) <= 300),
  filename text not null check (char_length(filename) between 1 and 180),
  expires_at timestamptz not null,
  created_at timestamptz not null default now()
);

alter table public.scan_links enable row level security;
revoke all on public.scan_links from anon, authenticated;
grant select, insert, update, delete on public.scan_links to service_role;

-- A failure here must not undo the tables above.
do $$
begin
  insert into storage.buckets (id, name, public, file_size_limit)
  values ('scan-links', 'scan-links', false, 83886080)
  on conflict (id) do update set file_size_limit = excluded.file_size_limit, public = false;
exception
  when others then
    raise notice 'The scan-links store was not created.';
end $$;

notify pgrst, 'reload schema';

-- The SQL editor should show true, true, true. If any value is false, the table was not created.
select
  to_regclass('public.resend_settings') is not null as resend_settings,
  to_regclass('public.scan_senders') is not null as scan_senders,
  to_regclass('public.scan_links') is not null as scan_links;
