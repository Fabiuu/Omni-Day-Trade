# Item 9: aceite da cobertura existente de stake e limite diário

Escopo: cálculo, plano da borda e runner simulado em DEMO. Este documento não altera o motor, as flags, os testes nem a stake.

## Evidência

Na main `cf01965e63aedb7c64d0567c2b91033bcf3f9b71`, três execuções dirigidas com `PYTEST_BLOCK_EXTERNAL_SOCKET=1` somaram **75 testes únicos, EXIT 0 em cada execução, B=0 e zero skips** (62 + 10 + 3). Sem conta, corretora externa, ordem real ou acesso ao PC.

| Cobertura | Prova |
| --- | --- |
| Tiers de confiança | `tests/test_update1_stake_cadeia.py`: confiança ≥ 0,65 usa a base inteira; de 0,55 até abaixo de 0,65, metade; abaixo de 0,55, sombra sem stake. Entrada forçada vai para sombra. Confiança bruta é identificada como não calibrada. `tests/test_borda_calibracao_3b.py` e `tests/test_plano_borda.py` verificam a aplicação ao plano. |
| Kelly limitado | Os testes da cadeia e do plano verificam US$ 1 sem habilitação explícita, mesmo com saldo alto. Com `kelly_apto=True`, o cálculo aplica 1% do saldo, com piso de US$ 1 e teto de US$ 5. O recorte prova o cálculo condicionado, não a elegibilidade do runner. |
| Limite diário | A [PR #226](https://github.com/Fabiuu/Omni-Day-Trade/pull/226) ligou painel e relay; `tests/test_item9_limites.py` cobre entrada, limpeza e precedência dos limites. A [PR #227](https://github.com/Fabiuu/Omni-Day-Trade/pull/227) acrescentou a prova de ponta a ponta: `tests/test_fiacao_item9_limite_diario_runner.py` confirma zero compra no limite ou quando a exposição reservada o ultrapassa, preserva o motivo no log e demonstra que limite vazio fica desligado. O plano também abate as reservas em cascata. |
| Sem martingale | A cadeia aceita redução de streak e rejeita multiplicador acima de 1. Na prova da #227, uma ou três perdas não aumentam a stake fixa. Em `tests/test_v22x37zo_anti_martingale_demo_run.py`, depois de liquidar uma perda, a próxima compra simulada mantém os mesmos US$ 3,50 do config. |

## Regra vigente no runner

Por decisão do titular, o runner mantém a stake fixa definida manualmente por ele. A borda 3B usa o plano para separar sombra de entrada, mas o cálculo do tier e a base Kelly não mudam o valor da compra. `scripts/aceite_1_live_demo.py` chama `executar_borda_async` sem habilitar Kelly ou passar saldo, e a decisão é persistida com `risk.forex_cfg.stake_usd`. Isso é intencional: os testes de tiers e Kelly comprovam o cálculo e o plano, e os testes do runner comprovam o limite diário e a preservação da stake manual após perdas.

## Provas locais

| Recorte | Testes | SHA-256 do JUnit |
| --- | ---: | --- |
| Cadeia, plano, calibração 3B, limites e anti-martingale | 62 | `51654c4ddaf5983ad1aab9dd70f46c3f3656c69b53a1fd686bf2290641d1d97c` |
| Runner de limite diário, primeiro lote | 10 | `8405ce2c0889f367d8476113eebe573fc08de896c236661fcd065fd2d4a83dc2` |
| Runner de limite diário, comportamentos T4 e T6 | 3 | `32cd639b62204fcc2e7bba71c3382284191e21655443e7dee6329ba21a0fb548` |
