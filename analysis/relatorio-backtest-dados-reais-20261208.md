# Backtest com dados reais — evidência preliminar (VM, 08/12/2026)

> **Status: EVIDÊNCIA PRELIMINAR. Isto NÃO é a prova do item 4.**
> A prova do item 4 segue o critério vigente: o primeiro download real
> de candles tem que rodar a partir do PC da recepção ou do Cloud Shell.
> O que está registrado aqui rodou a partir da VM e vale como evidência
> do comportamento do backtest com dados reais — não como prova.

## Contexto

- Nightly run `48082751138` (main `ef1f8d6`, 2026-12-08T14:33:08Z):
  exit 3, marcador `{"motivo": "ValueError", "status": "sem_sinal"}`.
  Step de coleta 14:33:44 → 14:35:09 UTC (~84 s antes de falhar).
  O log do Actions não trazia a mensagem da exceção — só o tipo —
  porque o marcador registrava só `type(exc).__name__`.
- Gap de diagnóstico fechado pela PR #256 (merge `caf0916`): o marcador
  `sem_sinal` passou a incluir a mensagem sanitizada da exceção
  (primeira linha, até 200 caracteres). Se o nightly de 09/12 falhar,
  a causa sai diagnosticável no artefato.
- Discriminador vigente: nightly de 09/12 (cron 03:17 UTC). Se falhar
  de novo, pesar retry com backoff por par em `baixa_pares` ou coleta
  fora do Actions. Retry/backoff NÃO está nesta PR — só se falhar de
  novo.

## Coleta manual a partir da VM (código exato da main `ef1f8d6`)

- Coleta pública via `analysis/candles.py` (`baixa_pares`), websockets
  17.4 — mesma versão do nightly (pin em `requirements-aceite1.txt`).
- 25 pares, na mesma ordem do nightly: TODOS OK em 113,4 s
  (~4,5 s/par), 5.554 velas cada.
- Janela: 2026-09-16 13:45 BRT → 2026-12-08 22:00 BRT.
- A coleta manual funcionou: pela regra vigente, a falha do nightly
  de 08/12 foi classificada como transitória. Não distinguido: falha
  única no Actions pode ser transitória ou persistente no egress do
  Actions — o discriminador é o nightly de 09/12.

## Backtest completo nos dados reais baixados (VM, rc=0)

Comando: `scripts/backtest_m15.py --candles-dir <dir> --json`.

| Métrica | Valor |
|---|---|
| n (ops) | 135.933 |
| acerto | 0,4921 (49,21%) |
| breakeven (payout TOTAL 1,75) | 0,5714 (57,14%) |
| pnl (stake 1) | -18.863,25 |
| acima do breakeven | false |
| pares_sem_dados | [] |

Recorte EURUSD: n=5.431, acerto 0,4881 (48,81%), pnl -791,75.

## Achado central (registrado para o item 4)

Sinais determinísticos, sem LLM/Atlas/TimeMachine: **49,2% de acerto
contra 57,1% de breakeven** — abaixo do breakeven. O edge do motor, se
houver, tem que vir das camadas LLM/aprendizado, fora deste backtest.

## O que falta para fechar o item 4

1. Primeiro download real a partir do PC da recepção ou do Cloud Shell
   (critério vigente da prova).
2. Backtest sobre esses dados, com o mesmo relatório (n, acerto,
   breakeven, pnl, por par).
3. Resultado do nightly de 09/12 (discriminador transitório vs.
   persistente no Actions).
