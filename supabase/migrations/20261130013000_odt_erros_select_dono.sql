-- Aplicada em 30/11/2026 01:30 EST pelo SQL Editor do projeto
-- omni-day-trade-relay (ref SEU_PROJETO_REF), com ordem do usuario
--. Somente leitura da tabela odt_erros para a conta
-- do dono (auth.uid abaixo = dono@exemplo.com). Sem escrita,
-- sem acesso para anon nem para as demais contas. RLS ja estava ligado.
create policy odt_erros_select_dono on public.odt_erros
  for select to authenticated
  using (auth.uid() = 'd305f647-7775-4480-a5eb-632f2e89baa4'::uuid);

-- Reversao:
-- drop policy odt_erros_select_dono on public.odt_erros;
