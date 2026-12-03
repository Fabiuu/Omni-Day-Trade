-- PENDING: apply before deploying this relay payload.
-- Latencia sinal->preenchimento (item 13): resumo agregado por janela, jsonb, sem texto livre.
alter table public.odt_status add column if not exists latencia jsonb;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then drop column latencia.
