-- Add the technician role in its own migration. PostgreSQL will not let the
-- next migration use a new enum value until this one has committed.

alter type public.member_role add value if not exists 'technician';
