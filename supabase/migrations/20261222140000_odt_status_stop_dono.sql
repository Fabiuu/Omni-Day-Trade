-- bug 14 (auditoria): montar_status sempre enviou stop_dono e a
-- coluna constava em supabase/odt_status_colunas.json, mas nenhuma
-- migration a criava; a base respondia PGRST204 e o ciclo inteiro do
-- relay (heartbeat + comandos) falhava. O relay agora sobrevive sem a
-- coluna (remove a chave e refaz o upsert), mas a coluna e o destino
-- certo: o painel online volta a enxergar o STOP_DONO.
-- Escopo: so ADD COLUMN IF NOT EXISTS, nullable, sem tocar RLS nem
-- linhas existentes.
alter table public.odt_status
  add column if not exists stop_dono boolean;

notify pgrst, 'reload schema';

-- Reversao (so se necessario):
-- alter table public.odt_status drop column if exists stop_dono;
