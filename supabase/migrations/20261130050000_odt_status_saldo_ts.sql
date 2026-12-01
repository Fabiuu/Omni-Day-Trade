-- Aplicada (registro de migração).
-- Motivo: com ODT_SALDO_ULTIMO=1 o relay envia saldo_demo_ts (epoch do ultimo
-- saldo conhecido) para o painel mostrar "atualizado as HH:MM".
-- Escopo: so ADD COLUMN IF NOT EXISTS, NULLABLE, sem DEFAULT, sem tocar RLS,
-- politicas nem linhas existentes.
alter table public.odt_status
  add column if not exists saldo_demo_ts bigint;
