-- Aplicada (registro de migração).
-- Consulta posterior confirmou os seis kinds abaixo. Sem RLS/policies/linhas/env.
-- Aplicacao usou BEGIN/COMMIT e DROP pelo nome observado odt_commands_kind_check.
-- Motivo: o CHECK original de odt_commands.kind aceita so ('stop','resume').
-- A rota /api/forex/relay/command (Vercel) tambem enfileira pause, unpause,
-- set_stake e backtest. Com o CHECK antigo o INSERT volta HTTP 400 e a rota
-- responde "Fila Supabase indisponivel".
-- Escopo: so troca o CHECK de kind. Nao toca RLS, politicas nem linhas.
-- Item 9 (2026-12-07): CHECK estendido com 'set_limite_diario' e
-- 'set_limite_sessao' (limites de perda manuais). REAPLICAR no Supabase
-- (SQL Editor) antes do merge — o arquivo e idempotente (derruba o CHECK
-- de kind e recria).
do $$
declare c text;
begin
  for c in
    select conname from pg_constraint
    where conrelid = 'public.odt_commands'::regclass
      and contype = 'c'
      and pg_get_constraintdef(oid) ilike '%kind%'
  loop
    execute format('alter table public.odt_commands drop constraint %I', c);
  end loop;
end $$;
alter table public.odt_commands
  add constraint odt_commands_kind_check
  check (kind in ('stop','resume','pause','unpause','set_stake','set_limite_diario','set_limite_sessao','backtest'));
notify pgrst, 'reload schema';
