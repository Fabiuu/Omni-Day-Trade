-- PENDING: apply before deploying this relay payload.
-- Limites de perda manuais (item 9): valor configurado (ativo +
-- pendente) da sessao e do dia, texto no formato pinado do stake
-- ('' = limpar); real_ativo = REAL ativo na sessao atual (booleano,
-- mesma fonte que o runner usa). Sem a coluna, o relay descarta a
-- chave no PGRST204 e segue (chaves aditivas, ver
-- _CHAVES_ADITIVAS_SEM_COLUNA em engine/application/forex_demo_relay.py).
alter table public.odt_status add column if not exists limite_perda_diaria_usd text;
alter table public.odt_status add column if not exists limite_perda_diaria_usd_pendente text;
alter table public.odt_status add column if not exists limite_perda_sessao_usd text;
alter table public.odt_status add column if not exists limite_perda_sessao_usd_pendente text;
alter table public.odt_status add column if not exists real_ativo boolean;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then drop columns
-- limite_perda_diaria_usd, limite_perda_diaria_usd_pendente,
-- limite_perda_sessao_usd, limite_perda_sessao_usd_pendente, real_ativo.
