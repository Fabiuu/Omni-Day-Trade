-- Aplicada (registro de migração).
-- 12:59 EST) e PROVADA: information_schema 1 linha jsonb, GET REST
-- 200, notify pgrst 'reload schema'; rollback anotado (drop column).
-- Motivo: A5 (o dono, 1o update) - o relay passa a enviar
-- acerto_direcional (jsonb: {total: {sinais,n,acertos,taxa,wilson95,
-- nulos,sem_candle}, aviso}) para o card read-only do painel.
-- Escopo: so ADD COLUMN IF NOT EXISTS, NULLABLE, sem DEFAULT, sem tocar
-- RLS, politicas nem linhas existentes.
alter table public.odt_status
  add column if not exists acerto_direcional jsonb;
