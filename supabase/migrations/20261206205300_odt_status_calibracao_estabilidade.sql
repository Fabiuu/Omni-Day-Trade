-- PENDING: apply before deploying this relay payload.
-- Estabilidade da calibracao confianca x acerto (item 12): veredito
-- {estavel, desvio_split_half, desvio_medidor, n} do split-half fora
-- da amostra + consistencia com o medidor, jsonb, sem texto livre.
alter table public.odt_status add column if not exists calibracao_estabilidade jsonb;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then drop column calibracao_estabilidade.
