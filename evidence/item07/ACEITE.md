# Item 7: aceite da stake fixa, sem martingale (11/12)

Modo: DEMO (conta virtual da Deriv), sem conta real. A evidência é a suíte de testes (simulações comportamentais offline) — não são dados reais de trades DEMO do PC.

## Resultado

A stake do Forex é fixa e obrigatória, sem martingale: após uma perda, a próxima compra DEMO sai com o MESMO stake do config, nunca maior. Implementação na PR #171 (merge 06/12/2026).

| Medida | Resultado |
| --- | --- |
| Stake obrigatória (sem default) | `test_omitido_e_typeerror` — omitir a stake levanta TypeError; não há default. |
| Envelope da stake | `test_parse_stake_usd_recusa_valores_invalidos` e `test_stake_de_valor_recusa_valores_invalidos` — recusam 0, negativo, NaN, Inf e valores inválidos. |
| Anti-martingale (run simulado) | `test_demo_apos_perda_o_proximo_buy_mantem_o_stake` — ciclo completo simulado: o contrato anterior liquida em PERDA e a compra DEMO seguinte sai com o mesmo stake do config. |
| Guard REAL só aceita o stake digitado | `test_real_guard_so_aceita_o_stake_digitado_mesmo_apos_perdas` — mesmo após perdas, o guard só aceita o stake digitado. |
| Preço do buy só do config/guard | `test_price_do_buy_vem_so_do_config_ou_do_guard_real` — o preço do buy vem só do config (DEMO) ou do guard REAL. |
| Ledger pinando a stake | `tests/test_forex_ledger_stake_pin.py` — o ledger grava a stake da operação. |

## Fonte

- Implementação: PR #171 ("stake obrigatório e fail-closed no DEMO (1b)"), MERGED 06/12/2026, merge squash `5babcb8a`, branch `wip/stake-a-plus`. Suite completa com B=0 (13.196 testes).
- Testes anti-martingale: `tests/test_v22x37zo_anti_martingale.py` e `tests/test_v22x37zo_anti_martingale_demo_run.py`.
- Testes de envelope/obrigatoriedade: `tests/test_forex_stake_cfg.py`, `tests/test_forex_stake_de_valor.py`, `tests/test_forex_stake_obrigatorio.py`, `tests/test_forex_ledger_stake_pin.py`.

## Nota honesta sobre a força da prova

A evidência é a suíte de testes — simulações comportamentais que provam a lógica da stake como propriedade determinística de código (stake fixa, sem aumento após perda, sem default, envelope recusando inválidos). NÃO são dados reais de trades DEMO do PC: nenhum trade real (nem DEMO) foi usado para provar que a stake se mantém fixa em operação. A prova cobre o comportamento do código, não a operação ao vivo.

## Pendente

- Confirmação com dados reais de trades DEMO do PC (stake fixa ao longo de perdas em operação), quando houver janela de acesso ao PC.
- Item 9 (stake por confiança) constrói sobre esta base; a lacuna dele é separada e não é coberta por este aceite.
