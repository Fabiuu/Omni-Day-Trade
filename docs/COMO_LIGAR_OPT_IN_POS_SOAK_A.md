# Como ligar as flags opt-in novas depois do soak A (nada e ligado aqui)

Regra: DEMO apenas. REAL so por clique humano. Nada abaixo entra no perfil
sem decisao do DONO e sem soak A concluido. Tabela de todas as flags:
`docs/FLAGS_OPT_IN.md` (gerada); efeito e rollback: `docs/FLAGS_OPT_IN_NOTAS.txt`.

## ODT_MEMORIA_CONSOLIDADA (aprovada em decisão registrada, ligar depois do soak A)
1. Passo: adicionar `'ODT_MEMORIA_CONSOLIDADA': '1'` em `_PERFIL_ENV_FIXA`
   (`scripts/launcher_demo_continuo.py`) em um commit proprio, com teste que
   fixa o valor, e novo pacote.
2. Efeito: resumo diario por agente e por par em `agents-memory/consolidado/`,
   lido junto da memoria normal antes de votar (`results.consolidado_diario`).
   Se o pacote de memoria passar de 4096 bytes, o consolidado e cortado
   primeiro.
3. Verificar no soak: arquivos `consolidado/<dia>.json` aparecem; nenhum
   registro de `agents-memory/DEMO` some (a memoria nunca e apagada).
4. Rollback: tirar a linha do perfil. Os arquivos derivados podem ficar.

## ODT_RECONCILIA_UNKNOWN (so DEMO)
1. Passo: so se o DONO decidir; mesmo caminho de commit/teste/pacote.
2. Efeito: no startup do runner, se existir intent unknown sem contrato, uma
   leitura portfolio e uma profit_table (somente leitura). Prova da corretora
   = resolved_no_buy com evidencia em `unknown_resolution_evidence`; sem prova
   segue unknown. Menos de 900 s da reserva: 1 retentativa aos 900 s, depois
   manual_review.
3. Limites: em leitura REAL nao roda. Formato real de portfolio/profit_table
   com unknown ainda nao foi visto (HIPOTESE: campos purchase_time/date_start);
   duvida de formato cai em manual_review. Pendencia do REAL: precisa da conta
   REAL e decisao do DONO.
4. Rollback: tirar a flag. Nada a desfazer no ledger (o estado resolvido fica
   com a evidencia gravada).

## ODT_RESERVA_FALLBACK_PCT
Ligar so com dados da sonda mostrando falha de prazo no fallback. Valor de 10
a 90. Rollback: tirar a flag.
