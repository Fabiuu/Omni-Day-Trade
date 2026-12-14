# Walk-forward sem vazamento (item 25)

janela: 2026-06-05 17:45 UTC a 2026-12-10 07:30 UTC
payout TOTAL 1.75, stake 1.00

## Teste por mes (treino acumulado antes)

| janela | n | wins | acerto | breakeven | IC 95% Wilson | conclusao | amostra_insuficiente |
|---|---:|---:|---:|---:|---:|---|---:|
| 2026-06 parcial (treino n=0, acerto -) | 35857 | 17811 | 0.4967 | 0.5714 | [0.4915, 0.5019] | abaixo | nao |
| 2026-07 (treino n=35857, acerto 0.4967) | 48490 | 24044 | 0.4959 | 0.5714 | [0.4914, 0.5003] | abaixo | nao |
| 2026-08 (treino n=84347, acerto 0.4962) | 44296 | 21876 | 0.4939 | 0.5714 | [0.4892, 0.4985] | abaixo | nao |
| 2026-09 (treino n=128643, acerto 0.4954) | 46609 | 22757 | 0.4883 | 0.5714 | [0.4837, 0.4928] | abaixo | nao |
| 2026-10 (treino n=175252, acerto 0.4935) | 46344 | 22860 | 0.4933 | 0.5714 | [0.4887, 0.4978] | abaixo | nao |
| 2026-11 (treino n=221596, acerto 0.4935) | 44563 | 22081 | 0.4955 | 0.5714 | [0.4909, 0.5001] | abaixo | nao |
| 2026-12 parcial (treino n=266159, acerto 0.4938) | 15631 | 7635 | 0.4885 | 0.5714 | [0.4806, 0.4963] | abaixo | nao |

## Totais

| janela | n | wins | acerto | breakeven | IC 95% Wilson | conclusao | amostra_insuficiente |
|---|---:|---:|---:|---:|---:|---|---:|
| TOTAL teste (soma das janelas) | 281790 | 139064 | 0.4935 | 0.5714 | [0.4917, 0.4953] | abaixo | nao |
| TOTAL corrida unica (referencia) | 281790 | 139064 | 0.4935 | 0.5714 | [0.4917, 0.4953] | abaixo | nao |

diferenca aquecimento (teste - unica): n=0, wins=0
estabilidade: 0 acima, 7 abaixo, 0 inconclusivos, 0 sem amostra (de 7 janelas)

## Notas

- entrada na abertura do candle seguinte ao sinal, expiracao de 15 min (fecho desse candle).
- fora: agentes LLM, Atlas e TimeMachine.
- resultado historico, NAO e garantia; nunca entra no aprendizado.
- janela de teste = mes corrido (UTC); treino = tudo antes.
- barreira: janela so le candles com epoch < fim; so contam ops com epoch na janela; aquecimento de 250 velas antes do inicio, passado puro.
- nenhum parametro ajustado: simula_par fixo; treino e referencia, nunca calibracao.
- breakeven = 1 / payout TOTAL medio do balde; IC = Wilson a 95%% (medidor_estatistica.wilson).
- conclusao usa o intervalo: 'acima'/'abaixo' so com o IC inteiro de um lado do breakeven; 'inconclusivo' se cruzar.
- amostra_insuficiente: n < 30; o numero continua exibido.
- empate de fecho = devolucao, fora da contagem de n.
- pares ausentes (sem arquivo de candles): frxUSDMXN, frxUSDPLN — pares sem arquivo no diretorio de candles (download fail-closed em buraco_fora_de_fim_de_semana na Deriv; nenhum candle inventado; fora do relatorio, nao contados como zero)
