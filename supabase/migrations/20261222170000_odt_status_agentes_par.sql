-- Parcial bug 9 (campo build 603): par da linha de votos do relay.
-- Sem ele, o painel online atribuia os votos do par mais recente ao
-- par exibido e os agentes oscilavam entre bordas. O relay sobrevive
-- sem a coluna (PGRST204 remove a chave e refaz o upsert, e 'par'
-- acompanha os votos), mas a coluna e o destino certo.
-- NAO APLICADA: aplicacao pendente de go explicito.
-- Escopo: so ADD COLUMN IF NOT EXISTS, nullable, sem tocar RLS nem
-- linhas existentes.
alter table public.odt_status
  add column if not exists agentes_par text;

notify pgrst, 'reload schema';

-- Reversao (so se necessario):
-- alter table public.odt_status drop column if exists agentes_par;
