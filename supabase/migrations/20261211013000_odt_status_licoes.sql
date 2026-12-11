-- PENDING: apply before deploying this relay payload.
-- Ciclo noturno (#340 motor / PR 3 do painel): licoes da reflexao
-- noturna no contrato de docs/ciclo-noturno-painel.md secao 3, jsonb
-- validado pelo motor (allowlist fixa de textos de reflexao, 11 papeis,
-- datas UTC inteiras; nunca texto livre).
alter table public.odt_status add column if not exists licoes jsonb;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then drop column licoes.
