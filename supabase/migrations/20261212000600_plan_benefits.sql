-- Benefit lines shown on the public pricing page. One benefit per line.
-- An admin edits them under Admin, Settings. Run this in the Supabase SQL editor.

alter table public.platform_settings
  add column if not exists free_benefits text not null default '',
  add column if not exists monthly_benefits text not null default '',
  add column if not exists yearly_benefits text not null default '';

alter table public.platform_settings
  drop constraint if exists platform_settings_free_benefits_check,
  drop constraint if exists platform_settings_monthly_benefits_check,
  drop constraint if exists platform_settings_yearly_benefits_check;

alter table public.platform_settings
  add constraint platform_settings_free_benefits_check check (char_length(free_benefits) <= 2000),
  add constraint platform_settings_monthly_benefits_check check (char_length(monthly_benefits) <= 2000),
  add constraint platform_settings_yearly_benefits_check check (char_length(yearly_benefits) <= 2000);
