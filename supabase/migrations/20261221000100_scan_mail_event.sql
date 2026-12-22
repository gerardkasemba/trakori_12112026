-- Keep the mail-service id and the latest delivery event for each closed-relay scan.
-- Run this in the Supabase SQL editor.

alter table public.scan_deliveries
  add column if not exists resend_id text not null default '' check (char_length(resend_id) <= 80);

alter table public.scan_deliveries
  add column if not exists last_event text not null default '' check (char_length(last_event) <= 40);

notify pgrst, 'reload schema';

select
  exists (
    select 1 from information_schema.columns
    where table_schema = 'public' and table_name = 'scan_deliveries' and column_name = 'resend_id'
  ) as resend_id,
  exists (
    select 1 from information_schema.columns
    where table_schema = 'public' and table_name = 'scan_deliveries' and column_name = 'last_event'
  ) as last_event;
