-- PENDING: apply before deploying this relay payload.
-- Exposicao por moeda (item 16): mapa {moeda: exposicao liquida} das ordens abertas DEMO, jsonb, sem texto livre.
alter table public.odt_status add column if not exists exposicao_moeda jsonb;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then drop column exposicao_moeda.
