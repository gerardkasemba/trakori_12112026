-- Offices without a dealer pay one flat price. There is no copier cap.
-- The older copier-count plans stay in the table so an old key can still be read,
-- and they leave the pricing page. Yearly is 10 months of the monthly price.
-- Run this after 20261212000400_office_licenses.sql.

update public.plans
set visible = false, updated_at = now()
where slug in ('starter', 'office', 'business', 'bigger');

insert into public.plans (slug, name, copier_limit, contact_only, monthly_cents, yearly_cents, visible, sort_order)
values ('flat', 'Office', null, false, 1900, 19000, true, 1)
on conflict (slug) do update set
  visible = true,
  contact_only = false,
  copier_limit = null,
  updated_at = now();
