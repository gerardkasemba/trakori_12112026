-- The office company, separate from the Windows computer name.
alter table public.trials
  add column if not exists company_name text not null default '' check (char_length(company_name) <= 160);
