-- The office PC name, so the admin trials list can show which computer is on a trial.
alter table public.trials
  add column if not exists computer_name text not null default '' check (char_length(computer_name) <= 120);
