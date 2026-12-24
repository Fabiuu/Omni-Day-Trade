-- Bug 9: quorum_dir do backend na mesma linha dos votos do relay.
-- Sem ele, o painel recontava so agentes role=vote e divergia do log.
-- O relay sobrevive sem a coluna (PGRST204 remove a chave e refaz o
-- upsert), mas a coluna e o destino certo.
-- NAO APLICADA: aplicacao pendente de go explicito.
-- Escopo: so ADD COLUMN IF NOT EXISTS, nullable, sem tocar RLS nem
-- linhas existentes.
alter table public.odt_status
  add column if not exists agentes_quorum_dir integer;

notify pgrst, 'reload schema';

-- Reversao (so se necessario):
-- alter table public.odt_status drop column if exists agentes_quorum_dir;
