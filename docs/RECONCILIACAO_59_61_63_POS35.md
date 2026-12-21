# Reconciliacao issues 59/61/63 e blocos pos-35 (2-8)

Regra vigente que substitui os textos antigos das tres issues
("up to 3 pairs per window", tetos de exposicao/correlacao e
cadencia): sem limite de operacoes simultaneas, qualquer par,
qualquer direcao, a qualquer momento (PR #571, squash a4900ec).
Protecoes mantidas: DEMO por padrao, stake, limite de perda
diaria, HALT e bloqueio de buy ambiguo. Onde uma issue antiga
pede teto/bloqueio removido por essa regra, vale a regra nova;
o item conta como reconciliado, nao como pendente.

## Issue 59 (itens 12, 13, 19)
- 12 calibracao 0.65/0.55: codigo+teste em main; campo auditado.
- 13 latencia/borda: codigo+teste; instalador provado em Windows
  limpo (PR #542).
- 19 revisao semanal domingo: provado com relogio simulado +
  execucao manual; confirmacao viva pos-instalacao (1o domingo).

## Issue 61 (itens 1, 16, 4, 11, 10, 15, 9)
- 1 multi-par: feito e ampliado pela regra sem limites (#571).
- 16 exposicao correlacionada: bloqueio removido pela regra sem
  limites (#571); reconciliado, nao reintroduzir teto.
- 4 payout como peso/breakeven: codigo+teste em main.
- 11 contratos 15min melhor payout/EV: fiado no dispatch (#564).
- 10 Kelly: gate >=200 liquidadas e acerto > breakeven+2pp (#557).
- 15 streak de perdas reduz stake: codigo+teste em main.
- 9 stake fixa, sem martingale, limite de perda configuravel na
  engrenagem (local, #553); limite invalido = recusa.

## Issue 63 (itens 8, 7, 18, 5)
- 8 backtest meses de candles reais + replay: analysis/backtest.py
  e replay offline (#559); resultado abaixo do breakeven registrado.
- 7 medidor de acerto por par/hora/direcao/agente: ligado.
- 18 DXY/Atlas bussola: codigo+teste em main.
- 5 24h dias uteis, so noticia forte bloqueia: parcial, fecha
  pos-instalacao (24h do 1o dia util completo); sem noticia High
  o gate fica nao observado.

## Blocos pos-35
- 2 painel HALT/dado velho, ciclo noturno, RSS: #549/#551/#558.
- 3 analise paralela sem teto: #498/#512 e regra sem limites #571
  (empilha qualquer direcao; bloqueio de oposta removido).
- 4 seletor de idioma/primeira abertura/memoria: #549/#556.
- 5 modulos sem import inventariados, nada apagado: #551.
- 6 robustez: #552 e retencao aplicada; ver issue 35.
- 7 provas de campo juntas: campo auditado 19/20; resta item 5
  pos-instalacao e empilhar mesmo par em campo (0 ocorrencias,
  provado em teste) para decisao de release.
- 8 release/instalador: instalador verificado preparado e nao
  instalado; instalar e decisao do dono, apos as frentes de
  qualidade provadas em replay e DEMO vivo.

## Issues 8, 35, 372, 432 (estado apos esta PR)
- 8: feed publico ja estava nos 25; baselines e fila sombra
  alinhados aos 25 nesta PR (com migracao do CHECK antigo
  preservando linhas). Host finito segue subconjunto de 3:
  orchestrator/risk/proposal ainda validam os 3, ampliar o host
  e frente propria. Ouro: NAO entra sem recibo publico do ativo
  e prova DEMO; nenhum simbolo novo foi inventado.
- 35: retencao de backup ja existia (relatorio por padrao);
  cleanup_ticks existia sem chamador e foi ligado ao job diario,
  relatorio por padrao, apagar so com ODT_RETENCAO_APAGA=1.
- 372: payout_conf_ausente segue sem vetar; evento agora grava
  confianca_exigida e sombra_vetaria=true para medir a alternativa.
  Criterio proposto (nao adotado): decidir so com >=100 candidatos
  afetados em DEMO, comparando acerto/P-L dos que seriam vetados
  contra o breakeven do payout medio; mudanca so com decisao do dono.
- 432: parte sintetica provada (#548); instrumentacao monotonica
  ligada (mono_ns em toda linha do cycle-log e _mono_ns no journal)
  para ordenar recibo/STOP/liquidacao na proxima longa DEMO.
  Fechamento segue dependendo dessa prova de campo.

## Issues restantes (preparacao de medicao, sem fechamento)
- 59: itens 12/13 codigo+teste em main; item 19 provado com
  relogio simulado + execucao manual. Falta a confirmacao viva
  pos-instalacao (primeiro domingo); nao fechar antes dela.
- 63: itens 8/7/18 codigo+teste em main; item 5 parcial, fecha
  pos-instalacao (24h do primeiro dia util completo, so noticia
  forte bloqueando). Nao fechar antes dessa prova.
- 8: host finito alinhado aos 25 (tests/test_issue8_host_25.py):
  PAIRS = universo do recibo publico, ciclo default nos majors
  (MAJORS_PAIRS) e pairs=PAIRS roda os 25; orchestrator, proposal
  e transport validam os mesmos 25 (registry/orcamento 50 = 25x2);
  risco aditivo via forex_symbols (wrapper do streak repassa).
  Smoke limitado segue nos majors explicito. Captura observada
  recusa fora dos majors (fontes de noticia so mapeadas pra eles;
  nao inventar fonte). Resta, para ativo novo como ouro, recibo
  publico do ativo + prova DEMO. Nenhum simbolo inventado.
- 372/432: scripts/medicao_issues_372_432.py le cycle-log e journal
  (somente leitura) e resume afetados/breakeven da issue 372 e a
  ordem monotonica recibo/STOP/liquidacao da issue 432, com
  checklist do criterio: 372 amostra/breakeven medidos e desfecho
  dos que seriam vetados = None (evento sem chave de ligacao com
  a liquidacao; nao juntar por simbolo/hora); 432 prova_campo
  completa so com recibo+STOP+liquidacao, mono e zero inversao.
  E preparacao de medicao: nao adota criterio, nao muda gate e nao
  substitui a amostra DEMO (372) nem a longa DEMO (432) nem a
  decisao do dono. Nenhuma das cinco fecha sem a prova de campo/
  pos-instalacao descrita acima.
