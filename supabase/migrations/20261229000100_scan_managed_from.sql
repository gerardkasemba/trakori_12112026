-- An office that stays on the TraKoRi sending domain can choose the name
-- before @trakori.com. An empty value keeps the shared default, such as scan.
-- Run this in the Supabase SQL editor.

alter table public.scan_senders
  add column if not exists managed_from text not null default '' check (char_length(managed_from) <= 64);

create unique index if not exists scan_senders_managed_from_uidx
  on public.scan_senders (lower(managed_from))
  where managed_from <> '';

notify pgrst, 'reload schema';

select
  exists (
    select 1
    from information_schema.columns
    where table_schema = 'public'
      and table_name = 'scan_senders'
      and column_name = 'managed_from'
  ) as scan_senders_managed_from;
