# Item 4: aceite do backtest offline com candles reais (11/12)

Modo: offline (análise). Sem conta real, sem trade. Backtest sobre candles reais da Deriv baixados por coleta pública.

## Resultado

Backtest completo nos dados reais, rodado da VM em 08/12/2026 (PR #257, merge `23571a0`). Comando: `scripts/backtest_m15.py --candles-dir <dir> --json`.

| Medida | Resultado |
| --- | --- |
| Coleta | 25 pares, todos OK em 113,4 s (~4,5 s/par), 5.554 velas cada. Janela 2026-09-16 13:45 BRT → 2026-12-08 22:00 BRT. Via `analysis/candles.py` (`baixa_pares`), websockets 17.4, código exato da main `ef1f8d6`. |
| n (ops) | 135.933 |
| Acerto | 49,21% |
| Breakeven (payout TOTAL 1,75) | 57,14% |
| pnl (stake 1) | -18.863,25 |
| Acima do breakeven | false |
| Pares sem dados | [] |
| Recorte EURUSD | n=5.431, acerto 48,81%, pnl -791,75. |

Achado central: sinais determinísticos, sem LLM/Atlas/TimeMachine — **49,2% de acerto contra 57,1% de breakeven**, abaixo do breakeven. O edge do motor, se houver, tem que vir das camadas LLM/aprendizado, fora deste backtest.

## Fonte

- Relatório: `analysis/relatorio-backtest-dados-reais-20261208.md` (PR #257, merge 09/12/2026).
- Nightly que motivou a coleta manual: run `48082751138` (main `ef1f8d6`, 2026-12-08T14:33:08Z), exit 3, marcador `{"motivo": "ValueError", "status": "sem_sinal"}`. A coleta manual funcionou, então a falha do nightly de 08/12 foi classificada como transitória. O gap de diagnóstico foi fechado pela PR #256 (merge `caf0916`): o marcador `sem_sinal` passou a incluir a mensagem sanitizada da exceção.
- Backtest rc=0.

## Nota sobre o critério

O relatório da #257 registra que o critério vigente da prova era o primeiro download real a partir do PC da recepção ou do Cloud Shell — e que o download desta evidência rodou a partir da VM. Decisão em 11/12: aceitar esta evidência (coleta pública dos 25 pares + backtest completo com n=135.933) como fechamento do aceite formal do item 4. O download a partir do PC/Cloud Shell segue como passo futuro, não como bloqueio deste aceite.

## Pendente

- Primeiro download real a partir do PC da recepção ou do Cloud Shell, com backtest sobre esses dados no mesmo formato (n, acerto, breakeven, pnl, por par), quando houver janela de acesso ao PC.

## Diagnóstico dos nightlies seguintes

- [Agendado de 09/12](https://github.com/Fabiuu/Omni-Day-Trade/actions/runs/48354501462), `bf4799f`: o JSON do artefato registrou `sem_sinal`, `InvalidStatus` e HTTP 429 na abertura do WebSocket. O [disparo manual posterior, no mesmo SHA](https://github.com/Fabiuu/Omni-Day-Trade/actions/runs/48358048428), passou nos 25 pares (nenhum sem dados): 135.936 sinais históricos, 49,21% de acerto e 57,14% de breakeven. O 429 não se repetiu nessa comparação; isso não demonstra estabilidade do agendamento.
- [Agendado de 10/12](https://github.com/Fabiuu/Omni-Day-Trade/actions/runs/48615616864), `a6b21b2`: falhou por outro motivo, `buraco_fora_de_fim_de_semana`, conforme JSON do artefato. O resultado não identifica o par, a janela nem a origem da lacuna. A regra de validação não foi alterada.

Essas verificações não substituem o backtest acima, não são operações DEMO ao vivo e não envolvem o PC.
