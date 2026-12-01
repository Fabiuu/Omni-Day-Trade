-- PENDING: apply before deploying this relay payload.
-- Only sanitized machine reason codes, no free-form error details.
alter table public.odt_status add column if not exists halt_reason text;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then drop column halt_reason.
