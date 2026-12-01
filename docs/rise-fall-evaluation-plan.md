# Avaliacao isolada: Deriv Options, Rise/Fall, R_100

07/11/2026. Escolha de desenho: paper sombra primeiro. Nada neste documento
inicia negociacao nem consome saldo DEMO. Nenhuma ordem autorizada para agora.

## Escopo inicial

isolados e desligados deste caminho. R_75/R_50/1HZ100V nao sao o dataset inicial.
Noticias macro, calendario economico e sentimento de outros mercados nao devem
alimentar agentes sinteticos nem compor seu historico de treino.

## Quatro evidencias que nao podem ser confundidas

1. Dados fabricados para teste unitario: comprovam codigo, nunca performance.
2. Candles reais do instrumento sintetico: permitem analise temporal/offline,
   mas OHLC de minuto nao prova entrada/saida de um contrato Rise/Fall.
3. Paper sombra: decisao e voto gravados ANTES da entrada; identificacao de
   ativo/produto, duracao, UTC, direcao sem ambiguidade, regra de empate e
   precos de entrada/saida com fonte verificavel. Payout desconhecido permanece
   desconhecido. Resultado e simulacao, nao liquidacao confirmada pela corretora.
4. Contrato DEMO executado: proposta/payout, compra e liquidacao confirmados
   pela corretora, com identificadores e timestamps. Nao e dinheiro real,
   mas modifica saldo/conta e so podera iniciar depois da fase autorizada.

O placar de simulacao fica separado do placar de contratos. Nao promover peso
operacional ou `calibrated=True` a partir de OHLC proxy/paper. Separar treino,
validacao temporal e teste final; nao ajustar parametros no mesmo trecho usado
para anunciar acerto. Sem metas de lucro/acuracia prometidas.

## Identidade e proveniencia

Cada amostra deve vincular: broker, classe=synthetic_index, produto=options,
familia=rise_fall, simbolo=R_100, ambiente=paper ou demo, fonte e hash do dado,
UTC de decisao/entrada/expiracao/saida, duracao/unidade, versao da estrategia,
agente/modelo e voto, direcao semantica, allow_equals, precos com precisao,
quote/payout e evidencias de origem quando existentes.

Granularidade do candle nao e duracao do contrato. Nao completar campo ausente
com padrao silencioso. Sem quote real, calcular somente direcao paper, nao lucro
ou payout. Sem ticks/spots com semantica de entrada/saida confirmada, rebaixar a
avaliacao para OHLC proxy. Nao usar fechamento do candle como se fosse o tick
exato de entrada/expiracao do contrato.

O schema atual de candles usa(symbol,granularity_s,epoch). O placar legado
consulta agente+regime e nao possui toda esta identidade. Esses fatos sao gaps,
nao prova de isolamento completo. Nao migrar registros antigos atribuindo classe,
produto ou contrato por suposicao. Preservar legado; novo historico precisa de
namespace/proveniencia separados e filtros explicitos antes de influenciar peso.

## Ordem de implementacao e gates

A. Validar CSV real e consolidar causalidade/fechamento/isolamento do backend.
B. Construir contrato offline de amostras paper e armazenamento separado,
   sem conexao/order executor. Testar empate, timestamps, gaps, dados futuros,
   fontes divergentes, duplicatas, reinicio e ausencia de quote/payout.
C. Se houver feed/quote oficial read-only aprovado, ligar somente paper sombra,
   com evidencia antes da entrada e relatorio separado por produto/duracao.
D. Depois de revisar paper e confirmar escopo com o dono, preparar fase curta
   de execucao DEMO: verificacao positiva de conta virtual, saldo/ambiente,
   limite de stake e perda/quantidade diaria expressos, uma ordem por vez,
   kill switch, idempotencia e reconciliacao. Conta real ou ambiente incerto
   bloqueia antes da compra. O responsavel avisa o dono antes da ativacao.

Valores monetarios/quantidades/periodo da fase D ainda nao foram escolhidos.
"Stake minimo" depende do contrato oficial vigente, nao de um numero lembrado.
Nao colocar retry automatico de compra sem reconciliar o contrato anterior.

## Semantica oficial e verificacao pendente

Fonte oficial lida em07/11:
https://developers.deriv.com/docs/risefall
A regra textual diz: Rise vence se exit spot for estritamente maior que entry;
Fall vence se estritamente menor. Allow equals e uma variante distinta.
A lista API dessa pagina escreve Rise=PUT e Fall=CALL, diferindo da convencao
usada pelo codigo existente. Nao corrigir nem escolher mapeamento por memoria:
resolver com especificacao/contrato oficial atual e quote somente-leitura
antes de implementar qualquer caminho de ordem. Essa pendencia nao impede
regressoes offline com direcoes semanticas rise/fall, sem codigoAPI presumido.

https://developers.deriv.com/docs/get-contracts-for-a-symbol
https://developers.deriv.com/docs/workflows
Sao referencias de disponibilidade/fluxos. A leitura de uma receita de compra
na documentacao nao autoriza compra, login adicional, token ou chamada de rede.

## T113: isolamento inicial do placar implementado offline

`EvaluationScope` exige identidade explicita de broker/classe/produto/familia/
simbolo/ambienteDEMO. O placar focado cruza scope do resultado com simbolo do
signal; tanto consulta completa quanto janela e eventos de promocao/democao.
Sem scope, ou ambientepaper/CFD/forex/outrosimbolo, exclui evidencia. O runtime
binary padrao cria placar focado por simbolo antes de analisar. Legado nao foi
migrado, nao recebe DEFAULTR_100, nem vira treino confirmado por suposicao.

API/consultas legadas que criam Scoreboard semscope continuam visoes legadas;
nao sao o placar focado do runtime. Reportar isso ate atualizar esses consumidores.
Produtor de contratos confirmados com talproveniencia ainda nao ativado: o filtro
nao prova autenticidade de umresultado rotulado, nem substitui reconciliacao
comacorretora. Nenhumhistoriconovo/contratoDEMOfoicriado por este trabalho.
## T115: contrato paper60s isolado, nao ativado

`engine/backtest/paper_rise_fall.py` e um modulo offline semAPI/executor.
Padrao R_100/60segundos/USD1nominalsimulado.USD1 e nominal, nao minimoR_100
comprovado. A disponibilidade atual de1min paraR_100Rise/Fall ainda exige
confirmacao oficial especifica; a paginaDTrader divulga faixageral1s-365dias,
nao esse contrato. Fonte: https://trade.deriv.com/trading-platforms/deriv-trader

Registra decisao estritamente antes da entrada e exige spot no instante exato
expiracao; empate segue allow_equals explicito. Sem spotexato, fica unavailable,
sem arredondar ticknemsubstituircloseOHLC. Regra e simulacao direcional propria,
nao promessa de semantica exata da liquidacaoDeriv. Payout/lucro desconhecidos,
calibratedfalse, sempromocao e semresultadoDEMO. Semmotor/feed continuo ligado.

## T119: visualizacoes de acuracia alinhadas ao foco

`/scoreboard`, `/agents/accuracy`, `/agents/promotions` e
`/agents/relatorio-diario` passam a mostrar por padrao evidencia explicitamente
R_100/Deriv/synthetic_index/options/rise_fall/DEMO. Respostas incluem `view` e
`evaluation_scope`. Agregados antigos continuam acessiveis apenas por
`view=legacy`, rotulados como legado, sem migrar dados nem dar peso operacional.
O painel existente usa `/scoreboard` e assim deixa de mostrar `agent_scores`
sem proveniencia como se fosse o novo placar confirmado.

Teste e fixture nao sao autenticidade de resultado: produtor de evidencia real
continua pendente. Nenhuma compra/resultadocontrato foi produzido para preencher
essas telas. Sem amostra valida, exibem zero em vez de promover legado.

## T121: duracao isolada no placar

O escopo de avaliacao agora inclui duration_s; focoAPI60s por padrao. Runtime
passa sua duracao configurada, sem renomear120spara60s. Consulta acumulada e
janela exigem concordancia da duracao na decisao E na ordem com o escopo;
divergencias sao excluidas, nao resolvidas por adivinhacao. As colunas ja
existiam no schema. Eventos antigos sem esse campo nao promovem o foco novo.
Testeunitario fabricado continua nao sendo resultado real nem modelo treinado.
