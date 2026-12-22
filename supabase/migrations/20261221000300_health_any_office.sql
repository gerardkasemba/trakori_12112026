-- Integration checks come from any office PC running TraKoRi, including offices with no dealer.
-- Run this in the Supabase SQL editor after 20261221000200_integration_health.sql.

alter table public.health_checks
  add column if not exists office_pc text not null default '' check (char_length(office_pc) <= 64);
