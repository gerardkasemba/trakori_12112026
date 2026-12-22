-- Offices that download TraKoRi without a dealer: trial, plans, and signed licenses.
--
-- Prices live here. The office app never contains a price; its Buy button opens /pricing.
-- An office reads only its own rows. License, trial, and Stripe event tables are written
-- only by the server (the service role). A dealer-connected office is unchanged.

-- ---------------------------------------------------------------------------
-- Plans and settings
-- ---------------------------------------------------------------------------

create table public.plans (
  id uuid primary key default gen_random_uuid(),
  slug text not null unique check (slug ~ '^[a-z0-9-]{2,40}$'),
  name text not null check (char_length(name) between 2 and 80),
  -- Null means "contact us": no self-serve limit.
  copier_limit integer check (copier_limit is null or copier_limit between 1 and 100000),
  contact_only boolean not null default false,
  monthly_cents integer check (monthly_cents is null or monthly_cents between 0 and 100000000),
  yearly_cents integer check (yearly_cents is null or yearly_cents between 0 and 100000000),
  stripe_product_id text not null default '',
  stripe_monthly_price_id text not null default '',
  stripe_yearly_price_id text not null default '',
  visible boolean not null default true,
  sort_order integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Every Stripe price a plan has had. Existing subscribers keep the price they bought.
create table public.plan_prices (
  id uuid primary key default gen_random_uuid(),
  plan_id uuid not null references public.plans (id) on delete cascade,
  interval text not null check (interval in ('monthly', 'yearly')),
  cents integer not null check (cents between 0 and 100000000),
  stripe_price_id text not null default '',
  archived_at timestamptz,
  created_at timestamptz not null default now()
);
create index plan_prices_plan_idx on public.plan_prices (plan_id);

create table public.platform_settings (
  id integer primary key check (id = 1),
  trial_days integer not null default 30 check (trial_days between 0 and 365),
  grace_days integer not null default 7 check (grace_days between 0 and 90),
  yearly_discount_label text not null default '2 months free' check (char_length(yearly_discount_label) between 1 and 80),
  updated_at timestamptz not null default now()
);

insert into public.platform_settings (id) values (1);

create table public.price_changes (
  id uuid primary key default gen_random_uuid(),
  admin_user_id uuid references auth.users (id) on delete set null,
  admin_email text not null default '' check (char_length(admin_email) <= 254),
  subject text not null check (char_length(subject) between 1 and 80),
  field text not null check (char_length(field) between 1 and 80),
  old_value text not null default '' check (char_length(old_value) <= 500),
  new_value text not null default '' check (char_length(new_value) <= 500),
  created_at timestamptz not null default now()
);

create table public.discount_codes (
  id uuid primary key default gen_random_uuid(),
  code text not null unique check (char_length(code) between 2 and 40),
  percent_off integer check (percent_off is null or percent_off between 1 and 100),
  amount_off_cents integer check (amount_off_cents is null or amount_off_cents between 1 and 100000000),
  expires_at timestamptz,
  max_uses integer check (max_uses is null or max_uses between 1 and 1000000),
  stripe_promotion_code_id text not null default '',
  active boolean not null default true,
  created_at timestamptz not null default now(),
  check (percent_off is not null or amount_off_cents is not null)
);

-- ---------------------------------------------------------------------------
-- Offices, subscriptions, licenses
-- ---------------------------------------------------------------------------

create table public.office_accounts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null unique references auth.users (id) on delete cascade,
  company_name text not null check (char_length(company_name) between 2 and 160),
  contact_name text not null default '' check (char_length(contact_name) <= 120),
  email text not null check (char_length(email) between 3 and 254),
  stripe_customer_id text not null default '',
  custom_monthly_cents integer check (custom_monthly_cents is null or custom_monthly_cents between 0 and 100000000),
  custom_yearly_cents integer check (custom_yearly_cents is null or custom_yearly_cents between 0 and 100000000),
  custom_copier_limit integer check (custom_copier_limit is null or custom_copier_limit between 1 and 100000),
  created_at timestamptz not null default now()
);

create table public.subscriptions (
  id uuid primary key default gen_random_uuid(),
  office_id uuid not null references public.office_accounts (id) on delete cascade,
  plan_id uuid references public.plans (id),
  stripe_subscription_id text not null default '',
  stripe_price_id text not null default '',
  interval text not null check (interval in ('monthly', 'yearly')),
  status text not null check (status in ('trialing', 'active', 'past_due', 'canceled', 'unpaid', 'incomplete')),
  period_end timestamptz,
  cents integer not null default 0 check (cents between 0 and 100000000),
  latest_invoice_id text not null default '',
  pending_stripe_price_id text not null default '',
  pending_switch_on date,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index subscriptions_office_idx on public.subscriptions (office_id);
create unique index subscriptions_stripe_idx on public.subscriptions (stripe_subscription_id) where stripe_subscription_id <> '';

create table public.licenses (
  id uuid primary key default gen_random_uuid(),
  office_id uuid not null references public.office_accounts (id) on delete cascade,
  plan_id uuid references public.plans (id),
  plan_name text not null check (char_length(plan_name) between 1 and 80),
  -- Copied at purchase. Lowering a plan's limit later does not change this.
  copier_limit integer check (copier_limit is null or copier_limit between 1 and 100000),
  billing text not null check (billing in ('monthly', 'yearly')),
  status text not null default 'active' check (status in ('active', 'revoked', 'locked')),
  valid_until date not null,
  company_name text not null check (char_length(company_name) between 1 and 160),
  move_reset_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now()
);
create index licenses_office_idx on public.licenses (office_id);

create table public.license_activations (
  id uuid primary key default gen_random_uuid(),
  license_id uuid not null references public.licenses (id) on delete cascade,
  pc_hash text not null check (char_length(pc_hash) = 64),
  computer_name text not null default '' check (char_length(computer_name) <= 120),
  activated_at timestamptz not null default now(),
  last_seen_at timestamptz,
  moved_away_at timestamptz
);
create index license_activations_license_idx on public.license_activations (license_id);
create unique index license_one_active_pc on public.license_activations (license_id) where moved_away_at is null;

-- One trial per office PC. The hash is of the PC id, not a name we can read.
create table public.trials (
  pc_hash text primary key check (char_length(pc_hash) = 64),
  started_on date not null,
  ends_on date not null,
  email text not null default '' check (char_length(email) <= 254),
  created_at timestamptz not null default now()
);

create table public.stripe_events (
  id text primary key check (char_length(id) between 3 and 255),
  received_at timestamptz not null default now()
);

-- Launch prices. Yearly is 10 months of the monthly price. An admin can change these.
insert into public.plans (slug, name, copier_limit, contact_only, monthly_cents, yearly_cents, visible, sort_order)
values
  ('starter', 'Starter', 2, false, 1900, 19000, true, 1),
  ('office', 'Office', 5, false, 3900, 39000, true, 2),
  ('business', 'Business', 15, false, 7900, 79000, true, 3),
  ('bigger', 'Bigger', null, true, null, null, true, 4);

-- ---------------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------------

alter table public.plans enable row level security;
alter table public.plan_prices enable row level security;
alter table public.platform_settings enable row level security;
alter table public.price_changes enable row level security;
alter table public.discount_codes enable row level security;
alter table public.office_accounts enable row level security;
alter table public.subscriptions enable row level security;
alter table public.licenses enable row level security;
alter table public.license_activations enable row level security;
alter table public.trials enable row level security;
alter table public.stripe_events enable row level security;

revoke all on public.plans, public.plan_prices, public.platform_settings, public.price_changes,
  public.discount_codes, public.office_accounts, public.subscriptions, public.licenses,
  public.license_activations, public.trials, public.stripe_events
  from anon, authenticated;

grant select on public.plans, public.platform_settings to anon, authenticated;
grant select on public.plan_prices, public.price_changes, public.discount_codes to authenticated;
grant select on public.office_accounts, public.subscriptions, public.licenses, public.license_activations to authenticated;

grant select, insert, update, delete on public.plans, public.plan_prices, public.platform_settings,
  public.price_changes, public.discount_codes, public.office_accounts, public.subscriptions,
  public.licenses, public.license_activations, public.trials, public.stripe_events
  to service_role;

-- Visible plans are public. A hidden plan is visible to a TraKoRi admin only.
create policy plans_select on public.plans for select to anon, authenticated
  using (visible or public.is_platform_admin());

create policy plan_prices_select on public.plan_prices for select to authenticated
  using (public.is_platform_admin());

create policy platform_settings_select on public.platform_settings for select to anon, authenticated
  using (true);

create policy price_changes_select on public.price_changes for select to authenticated
  using (public.is_platform_admin());

create policy discount_codes_select on public.discount_codes for select to authenticated
  using (public.is_platform_admin());

create policy office_accounts_select on public.office_accounts for select to authenticated
  using (user_id = (select auth.uid()) or public.is_platform_admin());

create policy subscriptions_select on public.subscriptions for select to authenticated
  using (
    exists (
      select 1 from public.office_accounts o
      where o.id = office_id and (o.user_id = (select auth.uid()) or public.is_platform_admin())
    )
  );

create policy licenses_select on public.licenses for select to authenticated
  using (
    exists (
      select 1 from public.office_accounts o
      where o.id = office_id and (o.user_id = (select auth.uid()) or public.is_platform_admin())
    )
  );

create policy license_activations_select on public.license_activations for select to authenticated
  using (
    exists (
      select 1 from public.licenses l
      join public.office_accounts o on o.id = l.office_id
      where l.id = license_id and (o.user_id = (select auth.uid()) or public.is_platform_admin())
    )
  );

-- trials and stripe_events have no policies. Only the service role can use them.
