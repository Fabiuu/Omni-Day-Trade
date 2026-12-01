# Volume Profile e POC: calculo isolado de sombra

Estado em 07/11/2026: somente matematica offline, sem voto, decisao, ordem ou
integracao ao motor. `engine/signals/volume_profile.py` reutiliza
`CandleWithVolume` e retorna `VolumeProfileResult` imutavel.

## Contrato

- `compute_volume_profile(candles, current_epoch, market_kind=..., volume_source=..., bins=24)`.
- Apenas candles totalmente fechados: epoch + granularity_s <= current_epoch.
  Candles futuros nao alteram bounds, volume ou validacao OHLCV. Metadata temporal
  invalida que impede determinar fechamento e recusada.
- Os selecionados devem ser cronologicos, unicos, mesmo simbolo/granularidade,
  OHLC finito coerente e volume estritamente positivo finito, sem bool/string.
- Mercado sintetico e sempre indisponivel, mesmo com volume informado.
  `trade` e `tick` sao declaracoes de origem do chamador, nao verificacao de fonte.
  Nenhum adaptador de dados reais foi ligado a este modulo.
- Entre 2 e 256 bins e ate10000 candles fechados. Dados invalidos/overflow ou
  resolucao float insuficiente produzem indisponivel, nao um perfil parcial.
- Volume de cada candle e distribuido uniformemente pelo intervalo low/high,
  pela extensao de intersecao. Isso e aproximacao OHLCV, NAO o volume realmente
  negociado em cada preco. Nao recupera ticks, order book ou volume ausente.
- Ponto high==low vai inteiro para uma unica faixa; fronteira interna pertence
  a faixa superior, preco maximo a ultima. Todos pontos iguais produzem um
  unico bin de largura zero. Faixas nao nulas nunca colapsam por isclose.
- POC e o centro da faixa com maior volume; empate vai para menor preco.
  top_regions sao ate3 faixas individuais, nao zonas contiguas agrupadas.
- Conservacao da soma e checada com tolerancia1e-12. Calculos usam floats,
  nao precisao decimal arbitraria. Nao suporta extremos que excedem essa faixa.
- `shadow_only=True` e `calibrated=False` sempre. Tick recebe rotulo adicional
  `tick_proxy`; trade continua `ohlcv_uniform_range_proxy`, nunca perfil exato.
- Indisponivel retorna bins/regioes vazios, POCNone e total0. Sem fallback
  inventado de volume, confianca, peso, acuracia ou permissao de operar.

## Validacao

46 casos focados apos revisao humana independente: overlap manual, conservacao,
fronteiras, empate, ponto, ausencia de volume, NaN/inf/bool/string/None,
overflow agregado, futuro malformado, faixa muito estreita, cronologia,
sinteticos, rotulos e imutabilidade. Suite integrada1222 testes,2 avisos antigos.
Cobertura nao e evidencia de acuracia de trading nem resultado de contrato demo.

Sweep, reteste, estrategia e integracao visual/analistas nao estao neste passo.

## Detector de sweep/reteste isolado - T104

`engine/signals/sweep_retest.py` observa somente preco, sem exigir/inventar
volume. Nao autentica a origem do nivel, nao extrai nem recalcula POC e nao
liga nenhum indicador ao motor. O chamador deve fornecer obrigatoriamente
level, level_known_at, sweep_side, retest_tolerance e max_retest_candles.
Nenhum limiar de trading foi escolhido automaticamente.

Um low sweep exige low<level e close>level; high sweep e o simetrico.
Um candle posterior deve cruzar a banda inclusiva de tolerancia e fechar
no lado recuperado. Fechamento igual/contra o nivel invalida a espera.
Somente um sweep pendente; a janela e contada em candles, nao reinicia com
nova excursao. O candle de confirmacao nunca inicia outro evento. Eventos
exibem tempos de origem E fechamento/confirmacao. O nivel precisa ser conhecido
antes do inicio do sweep; level_known_at e instante de disponibilidade,
NAO o epoch do candle historico que originou um POC.

Selected deve ser serie contigua valida, mesma identidade/granularidade,
ate5000candles. Gap recusa todo resultado; nao preenche ou atravessa buraco.
Limite da janela1..100 explicito; banda/numero nao finito/bool/string recusados.
Futuros/em formacao nao alteram eventos ou validacao OHLC. Contexto temporal
invalido impede decidir fechamento e e recusado. Nao usar futuro para alterar
referencia historica. Prefixos de serie valida mantem os eventos confirmados.

Nao existem buy/sell, stop, alvo3x, entrada, tamanho, confianca, acuracia ou
calibracao. sweep_side e lado observado do nivel, nao recomendacao de operacao.
Todas observacoes continuam shadow_only=True/calibrated=False. Parametros
operacionais dependem de decisao e validacao posterior do dono.

T103 acrescentou62casos VolumeProfile adversariais, incluindo fixture de largura
menor que resolucao float corrigida com nextafter. T104 tem54casos apos revisao,
incluindo ambos lados,80prefixosporlado,causalidade,timeout/invalidation e tipos.
Suite integrada final1338aprovados/2avisos antigos. Dados todos offline/sinteticos,
sem desempenho de trading, Deriv ou Windows real inferido desse resultado.
