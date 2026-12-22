-- One TraKoRi driver per brand. Offices download it when they share a copier.
-- A file an office uploads for one copier is stored on that PC and is not in this table.
-- Run this in the Supabase SQL editor.

create table if not exists public.driver_pool (
  brand text primary key,
  label text not null,
  filename text not null,
  storage_path text not null,
  bytes bigint not null default 0,
  updated_at timestamptz not null default now()
);

alter table public.driver_pool enable row level security;

grant select, insert, update, delete on table public.driver_pool to service_role;

insert into storage.buckets (id, name, public, file_size_limit)
values ('driver-pool', 'driver-pool', false, 1073741824)
on conflict (id) do update set file_size_limit = excluded.file_size_limit, public = false;
