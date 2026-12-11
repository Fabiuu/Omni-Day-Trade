-- PENDING: apply before deploying this relay payload.
-- Ciclo noturno (#342 motor / #349 painel): cerebro_versao, cerebro_prova
-- e cerebro_troca no contrato de docs/ciclo-noturno-painel.md secao 3,
-- jsonb validado pelo motor (nunca texto livre; datas UTC inteiras).
alter table public.odt_status add column if not exists cerebro_versao jsonb;
alter table public.odt_status add column if not exists cerebro_prova jsonb;
alter table public.odt_status add column if not exists cerebro_troca jsonb;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then drop columns cerebro_versao, cerebro_prova, cerebro_troca.
