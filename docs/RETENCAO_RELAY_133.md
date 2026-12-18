# Retencao do relay (#133)

Estado: `odt_status` ja recebe UPSERT de uma linha atual pelo relay;
linhas historicas antigas e `odt_erros` ainda podem crescer sem teto.
`odt_trades` NAO entra nesta retencao (historico de operacoes).

Entregue em codigo, **sem aplicar no Supabase vivo e sem apagar dado**:

- Migracao `supabase/migrations/20261218000000_odt_retencao_relay.sql`
  cria resumos diarios agregados de `odt_status` e `odt_erros`
  (contagem por dia; erros tambem por papel, sem corpo bruto).
- Funcao `odt_retencao_relay(p_dias=90, p_apagar=false, p_lote=1000)`:
  dry-run por padrao; minimo de 30 dias; lote maximo de 5000;
  resumo gravado na mesma transacao antes de qualquer delete;
  nunca apaga a linha mais recente de `odt_status`.

Procedimento para executar um dia (decisao do dono, fora de horario de
operacao):

1. Exportar backup restauravel do intervalo bruto elegivel.
2. Aplicar a migracao e rodar dry-run; conferir elegiveis x resumo.
3. Com OK explicito, rodar lotes pequenos com `p_apagar=true`,
   conferindo contagens entre lotes.
4. Parar em qualquer divergencia; resumo agregado permanece.
