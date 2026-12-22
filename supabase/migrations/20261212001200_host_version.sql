-- The installer version office PCs should be running. A higher number
-- makes those PCs show a notice to download the new program.

alter table public.platform_settings
  add column if not exists host_version text not null default '1.0.0';

alter table public.platform_settings
  drop constraint if exists platform_settings_host_version_check;

alter table public.platform_settings
  add constraint platform_settings_host_version_check
  check (host_version ~ '^[0-9]+(\.[0-9]+){1,3}$');
