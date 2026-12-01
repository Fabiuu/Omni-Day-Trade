-- PENDING: apply before deploying this relay payload.
-- Atlas telemetry: sanitized numbers/reason/ts only, no free-form text.
alter table public.odt_status add column if not exists atlas jsonb;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then drop column atlas.
