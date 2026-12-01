# Pipeline de confiança sobre captura

`engine.backtest.capture_confidence` é uma referência offline e causal para candles já capturados. Ele não coleta dados, não chama modelos, não autentica, não cria ordens e não escreve journal ou banco.

## Política de referência

Para cada decisão, usa uma janela de até 100 candles fechados (mínimo 50), calcula `compute_indicators` e `detect_regime`, e cria CALL quando EMA-20 é maior que EMA-50 ou PUT quando é menor. Igualdade ou indicador inválido abstém. Os votos vêm de `TechnicalAnalyst`, `VolatilityAnalyst` e `EntryTimerAgent`; somente a janela fechada chega a eles.

A entrada de referência é a abertura do candle seguinte contíguo e o desfecho proxy é o fechamento desse mesmo candle. Empates são excluídos. Não há interpolação, preço intrabar, spread, slippage, payout nem liquidação de contrato. Portanto, isto não é backtest de lucratividade nem mede vantagem de trading.

A série é limitada a 5.000 candles. Toda janela que cruza uma lacuna declarada ou uma descontinuidade de época é excluída, sem preencher ou atravessar a lacuna. O corte70/30 é fixado pelos índices da entrada, depois do lookback e ANTES de excluir indicadores inválidos/lacunas/empates; rótulos de treino posteriores à primeira decisão de teste são expurgados. As estatísticas por agente E regime são congeladas antes da pontuação do teste e usam apenas treino, com mínimo explícito de30 votos elegíveis por agente/regime. Confiança zero não entra na amostra de peso. Regime sem histórico suficiente não herda peso de outro regime.

`compute_confidence` é executado com domínio `BINARY`, modelos ausentes e sem cortes. Mesmo que seu limiar interno de 30 votos seja atingido, todo registro e todo relatório deste pipeline exporta `calibrated: false`: OHLC-proxy não é resultado de contrato demo verificado. Capturas `synthetic` e `public_capture` permanecem não calibradas e nada é persistido no scoreboard real. O Brier do score é diagnóstico, não prova de probabilidade calibrada; o baseline usa apenas a taxa de vitória do treino.


## CLI

Após a integração do importador T96, execute localmente:

```bash
python scripts/validate_capture.py --input captura.csv --format csv \
  --as-of 2026-11-07T12:00:00+00:00 --source-kind public_capture \
  --out-dir resultados
```


Revisão independente corrigiu corte baseado em candidatos filtrados, falta de separação por regime, abstinências de confiança zero contadas para peso e rótulo temporal de abertura chamado fechamento. Testes de modelo não bastam: a revisão roda novamente fora do ambiente restrito e testa a integração real dos3 analistas. Todos os dados de teste continuam sintéticos.
