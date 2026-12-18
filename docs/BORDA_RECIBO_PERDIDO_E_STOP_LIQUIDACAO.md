# Borda do episodio: recibo perdido (issue 70) e STOP x liquidacao (issue 432)

Documento de causa-raiz e de operacao. Somente offsets relativos a
borda (`E` = instante da borda de entrada): nenhum horario de ordem,
identificador de contrato, login, ciclo ou simbolo de caso historico.

## Causa-raiz do timing da borda (issue 70)

O padrao recorrente era a decisao aprovada encostada na virada do
episodio, cerca de `E-1s`. Nesse ponto a janela reserva -> envio do
buy -> gravacao do recibo cruza o fim do episodio, e dois desfechos
opostos saiam da mesma janela aberta:

1. O guard final recusa o buy antes do envio: nenhum contrato existe,
   mas a intent ficava nao-terminal e o audit de encerramento
   derrubava o sistema (fail-closed, porem com parada total).
2. O buy executa no broker, mas o frame do recibo se perde ou o
   runner encerra antes de gravar o identificador do contrato: a
   intent fica `unknown`/`bought_unrecorded` e o boot seguinte cai em
   revisao manual, porque localmente nao ha prova do que existe.

Ou seja: nao era o relogio em si, e sim uma janela de prova aberta
exatamente onde o episodio termina. Qualquer atraso pequeno (guard,
rede, encerramento) decidia entre "sem compra sem resolucao" e
"compra sem registro".

## Defesas ja ligadas nessa janela

- Margem de envio: faltando menos de 3s para o fim do episodio, o
  runner nao cria intent (`episodio_sem_margem_envio`); sem intent
  nao ha orfa. Na margem exata a intent ainda e criada.
- Re-check pos-reserva: depois da reserva e antes do buy, a margem e
  conferida de novo (`episodio_sem_margem_envio_recheck`, com
  `recheck_buy_ms` no cycle-log); sem margem, a intent e resolvida
  sem ordem pelo caminho do corte, nunca fica orfa e nunca compra no
  rabo do episodio. Falha dessa resolucao escala para revisao manual.
- Recibo perdido com buy escrito: reconciliacao read-only limitada
  pelo portfolio, adotando somente com exatamente um contrato do
  mesmo simbolo, tipo, stake e janela da intent
  (`recibo_perdido_adotado`). Zero achados, ambiguidade ou falha
  (`recibo_perdido_sem_achado` / `recibo_perdido_adocao_falhou`)
  mantem o caminho fail-closed: `unknown` persiste, nunca ha reenvio
  de buy nem rotulo de nao-compra sem prova.
- Bloqueio so do par: par em revisao manual sai do universo e o
  restante segue operando (`par_bloqueado_manual_review`), em vez de
  parada total.
- Reconciliacao de boot: intents pendentes/`unknown` sao conferidas
  contra a evidencia read-only do broker antes de qualquer compra
  nova, com a mesma validacao estrita de timing da liquidacao
  (compra dentro da janela da reserva; reapresentacao divergente
  reprova em `profit_timing` e nada e aplicado).

## Metrica agregada de ocorrencias (issue 70)

`scripts/metrica_borda_recibo_perdido.py` le o cycle-log e devolve
somente contagens: por desfecho da allowlist acima, por faixa de
segundos ate a borda (`apos_borda`, `ate_1s`, `1_a_3s`, `3_a_5s`,
`5_a_30s`, `acima_30s`, `sem_campo`), cruzamento desfecho x faixa e
substatus `achado` em rotulo fechado. A faixa usa campos relativos ja
gravados (`entry_s`/`borda_epoch` menos `ts_epoch`, `restam_s`,
`decisao_antes_borda_s`, `segundos_desde_borda`); sem campo valido a
linha cai em `sem_campo`, sem estimativa. Nenhum identificador,
simbolo, timestamp ou texto livre sai na metrica.

Uso: `python scripts/metrica_borda_recibo_perdido.py cycle-log.jsonl`

## STOP x liquidacao atrasada (issue 432)

Cenario sintetico deterministico em
`tests/test_item8_stop_reconnect.py`: queda e reconexao durante a
consulta de liquidacao, STOP depois da borda seguinte e liquidacao
pendente reconciliada no boot posterior, preservando o assert de
ordens enviadas, timeout e TTL. Tres variantes:

- bordas distintas: duas compras, reconciliacao liquida as duas;
- mesma borda: quatro compras (duas por borda), o boot seguinte
  reapresenta os tempos reais de compra de cada contrato e todos
  liquidam;
- horario divergente: a reapresentacao contradiz o recibo persistido
  e a validacao reprova em `profit_timing`, mantendo o contrato em
  `bought_unrecorded` (fail-closed, sem afrouxar a janela).

Estresse deterministico no mesmo arquivo: 4 seeds registradas
(104729, 271828, 314159, 161803) x 600 casos = 2400 casos coerentes
nas duas fontes de evidencia (profit_table e POC), com offsets
relativos de reserva, compra, liquidacao atrasada e STOP antes ou
depois da liquidacao, mais 240 reapresentacoes divergentes que devem
reprovar. Contagem e seeds ficam no proprio teste. Execucao local sob
carga registrada na entrega: 40 repeticoes do estresse + metrica em
4 processos paralelos, 40/40 verdes (96 mil casos coerentes
executados no total, mesmas seeds).

Ressalva: o artefato historico nao registra a ordem de recibo, STOP,
reconexao e liquidacao, portanto nao ha replay historico; os cenarios
acima sao sinteticos e nao substituem prova de campo. A parte
sintetica do criterio esta coberta; a conferencia de ordem em journal
de campo continua dependendo de evidencia futura.
