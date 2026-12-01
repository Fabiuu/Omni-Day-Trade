-- NAO APLICADA. Aplicar so com go-ahead explicito do usuario para este SQL.
-- Motivo: o payload de montar_status (engine/application/forex_demo_relay.py)
-- tem 12 chaves que a tabela public.odt_status do projeto
-- omni-day-trade-relay (ref SEU_PROJETO_REF) nao possui; o POST falha
-- (HIPOTESE para o codigo exato: PostgREST 400 PGRST204). Diag do PC mostrou
-- as 12 chaves faltando; tipos das demais colunas compativeis.
-- Escopo: so ADD COLUMN IF NOT EXISTS, tudo NULLABLE, sem DEFAULT, sem NOT
-- NULL, sem tocar RLS, politicas nem linhas existentes. Tipos pelo valor
-- real de montar_status: dict/list/None -> jsonb, bool -> boolean,
-- str/None -> text.
alter table public.odt_status
  add column if not exists agentes_motivos      jsonb,
  add column if not exists agentes_pesos        jsonb,
  add column if not exists aprendizado          jsonb,
  add column if not exists backtest             jsonb,
  add column if not exists contrato_aberto_real jsonb,
  add column if not exists decisoes             jsonb,
  add column if not exists desempenho           jsonb,
  add column if not exists real_somente_leitura boolean,
  add column if not exists stake_usd            text,
  add column if not exists stake_usd_pendente   text,
  add column if not exists stats_dia_real       jsonb,
  add column if not exists tokei                jsonb;

-- Faz o PostgREST enxergar as colunas novas sem esperar o cache.
notify pgrst, 'reload schema';

-- Reversao (so se necessario; apaga o conteudo dessas colunas):
-- alter table public.odt_status
--   drop column if exists agentes_motivos,
--   drop column if exists agentes_pesos,
--   drop column if exists aprendizado,
--   drop column if exists backtest,
--   drop column if exists contrato_aberto_real,
--   drop column if exists decisoes,
--   drop column if exists desempenho,
--   drop column if exists real_somente_leitura,
--   drop column if exists stake_usd,
--   drop column if exists stake_usd_pendente,
--   drop column if exists stats_dia_real,
--   drop column if exists tokei;
