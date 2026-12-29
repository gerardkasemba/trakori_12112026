-- Field closed relay writes a sending-only Resend SMTP key onto the copier.
-- The master Resend key stays on TraKoRi Cloud.
-- Run this in the Supabase SQL editor.

alter table public.scan_senders
  add column if not exists smtp_key text not null default '' check (char_length(smtp_key) <= 200);

alter table public.scan_senders
  add column if not exists smtp_key_id text not null default '' check (char_length(smtp_key_id) <= 80);

notify pgrst, 'reload schema';

select
  exists (
    select 1
    from information_schema.columns
    where table_schema = 'public'
      and table_name = 'scan_senders'
      and column_name = 'smtp_key'
  ) as scan_senders_smtp_key;
