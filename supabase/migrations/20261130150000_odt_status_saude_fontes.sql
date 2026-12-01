-- PENDING: apply before deploying this relay payload.
-- Saude das fontes: sanitized estado/idade/erro/ultimo_ok per fonte, no free-form text.
alter table public.odt_status add column if not exists saude_fontes jsonb;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then drop column saude_fontes.
