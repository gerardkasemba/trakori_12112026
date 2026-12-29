-- Feedback left by a technician on the Field Tool dashboard.
-- Run this in the Supabase SQL editor.

create table if not exists public.field_feedback (
  id uuid primary key default gen_random_uuid(),
  name text not null default '' check (char_length(name) <= 80),
  email text not null default '' check (char_length(email) <= 120),
  message text not null check (char_length(message) between 8 and 2000),
  platform text not null default '' check (char_length(platform) <= 20),
  version text not null default '' check (char_length(version) <= 40),
  created_at timestamptz not null default now()
);

create index if not exists field_feedback_created_idx
  on public.field_feedback (created_at desc);

alter table public.field_feedback enable row level security;
revoke all on public.field_feedback from anon, authenticated;
grant select, insert, update, delete on public.field_feedback to service_role;

notify pgrst, 'reload schema';

select
  exists (
    select 1
    from information_schema.tables
    where table_schema = 'public'
      and table_name = 'field_feedback'
  ) as field_feedback;
