-- PENDING: apply before enabling the extended DEMO status payload.
-- Relay falls back without this column when PostgREST reports PGRST204.
alter table public.odt_status add column if not exists halt_details jsonb;
notify pgrst, 'reload schema';
