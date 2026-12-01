# Frente C: RSS contínuo + recuperação local da ingestão

8 de novembro de 2026. Só coleta das fontes do registro aprovado. Sem modelos,
sem ordens, sem fontes novas, sem chamadas além dos próprios feeds. Nada aqui
é evidência de operação, lucro ou frescor de mercado.

## O que isto fecha da auditoria A–E (08/11)

Item "RSS contínuo com lista permitida, cache/deduplicação" (PENDENTE): o
NewsRuntime já existente é uma rodada limitada de até 2h e nada o retomava.
Esta frente entrega a continuidade e a recuperação local, sem tocar em
modelos ou ordens. Não entrega deploy nem prova de loop ativo em host real —
isso depende do gate do ecossistema e de host autorizado.

## Arquivos

- `engine/jobs/rss_continuous.py` (novo): `ContinuousRssRunner` encadeia
  rodadas do NewsRuntime até parada. Parada controlada por arquivo-stop
  (caminho da bandeja "Sair" no futuro); backoff crescente com teto após erro
  de rodada (base 60s, máx 900s, latch após 5 erros seguidos); motivos
  terminais do NewsRuntime (db_limit, row_limit, disk_free_guard,
  all_sources_latched, rss_limit) latcham o runner sem retry. rss_limit É
  terminal: ru_maxrss é marca d'água alta do processo e nunca desce, então
  reabrir rodada seria loop apertado garantido (achado do dev A, v4).
  Ledger local `runner_rounds`: linha com finished_at NULL é prova de
  interrupção, nunca reescrita como sucesso nem podada; rodadas encerradas
  são podadas por idade (30d) e quantidade (1000), senão o ledger cresceria
  sem teto dentro do mesmo banco limitado a 32 MiB (achado do dev A, v4).
  Relatório atômico `omnidayt.rss_continuous.v1` com
  idade por fonte e rótulos honestos (orders/model_calls/trades = False).
- `engine/jobs/rss_recovery.py` (novo): recuperação pré-rodada. Classifica o
  status anterior sem confiar no rótulo (`possibly_running` nunca é mutado);
  marca run interrompida; move banco corrompido ou status inválido para
  quarentena renomeada (nada é apagado); retenção por idade (30 dias) e teto
  de linhas (9000, abaixo do limite duro de 10000 do NewsRuntime); destrava
  apenas latches transitórios de rede/prazo, com teto persistido de 3 por
  fonte. Relatório `omnidayt.rss_recovery.v1`.
  Contrato de crash do destrave (achado do dev A, corrigido na v4): o
  contador vive no espelho SQLite E no campo `unlatch_count` da entrada do
  status JSON, gravado na mesma escrita atômica que o novo status. Ordem:
  espelho primeiro, JSON depois. Crash entre os dois deixa espelho > JSON,
  assinatura exata de "tentativa paga, emissão pendente": a recuperação
  seguinte REEMITE o destrave sem cobrar (`retry_pending_repaid`). Episódio
  novo chega com contagens iguais (o runtime preserva o contador), então o
  teto nunca é contornado nem consumido sem retry.
- `engine/jobs/news_runtime.py` (alteração cirúrgica, opcional mas
  recomendada): parâmetro `should_stop` (padrão None = comportamento idêntico
  ao atual), checado entre fontes e rodadas, nunca durante um fetch. Sem ele,
  a parada controlada espera o fim da rodada (até 2h). Também preserva o
  `unlatch_count` do status anterior entre reescritas (contrato acima) e
  aceita medidor de RSS injetável (`rss_kb`, padrão = pico real do processo),
  senão a suíte completa de testes derruba o guard por estado global do
  processo (achado do dev A, v4). Única alteração em arquivo existente
  neste patch.
- `tests/test_C1_rss_recovery.py`, `tests/test_C2_rss_continuous.py` (novos):
  60 testes, todos locais (HTTP/relógio/sleep injetados). Nomes provisórios;
  o integrador pode reordenar na numeração do projeto.

## Arranque manual (CLI)

`python -m engine.jobs.rss_continuous --db <sqlite> --status <status.json>
--report <runner.json> [--stop-file <caminho>] [--max-rounds N] [--batch-two]
[--geopolitics]`. Arranque sempre manual pelo operador: nunca com o Windows,
nunca como serviço. httpx só é importado dentro do entrypoint; importar o
módulo não abre rede nem exige httpx. Código de saída 2 quando o runner
termina latchado. Falha dentro da própria recuperação segue a mesma política
de erro de rodada (backoff com teto).

## Limites honestos

- Testado só localmente (Python 3.10, pytest 9.2). Não testado em Windows,
  Codespace ou host real; sem nenhuma coleta de rede nova nesta frente.
- Continuidade é de COLETA. O frescor consumido pelos agentes continua sendo
  o status JSON do NewsRuntime, validado por `ecosystem_health`.
- `possibly_running` não prova processo vivo; é cautela para nunca mutar um
  estado potencialmente ativo. Dois runners na mesma base continuam proibidos
  por convenção; filelock dedicado fica para a frente de instalação.
- O destrave de latch transitório não reclassifica erro do provedor: só dá
  nova chance limitada a falhas de rede/prazo. Latch terminal nunca é tocado.
- Residual honesto do contrato de crash: uma quarentena do status JSON zera
  o contador do JSON (o espelho SQLite segue), então o primeiro destrave
  após uma quarentena sai sem nova cobrança; a partir daí as contagens se
  realinham. É no máximo uma reemissão por quarentena, e quarentena já é
  evento de operador.
- Os docs de operação não foram atualizados neste patch para não
  colidir com as outras frentes; atualização fica com o integrador B.
