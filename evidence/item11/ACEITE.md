# Item 11: payout cotado e payout comprado

Modo: DEMO simulado, sem conta real, sem rede externa e sem uso de dados do PC de operação. Base provada: `8240d3801cd613ffbc0778dd980dce4f496f3848`, checkout limpo somente leitura. Fiação do runner na [#235](https://github.com/Fabiuu/Omni-Day-Trade/pull/235); análise com fixture sintética na [#365](https://github.com/Fabiuu/Omni-Day-Trade/pull/365).

Os E2E selecionados verificam que uma diferença observada entre o payout cotado e o payout comprado fica registrada e que a liquidação simulada continua. Payout igual não vira divergência, valor inválido não derruba a liquidação, e registros legados não ganham campos novos indevidos. A análise usa apenas fixture sintética neste recorte; não afirma ter lido o journal do PC. A política para confiança ausente é uma decisão separada, registrada na [#372](https://github.com/Fabiuu/Omni-Day-Trade/issues/372).

## Prova offline

Python 3.13, namespace sem rede, evidência fora da árvore. Quatro lotes com `EXIT=0`, 26 testes distintos, zero falhas, erros ou skips.

| Recorte | Casos | SHA-256 do JUnit |
| --- | ---: | --- |
| `tests/test_update1_item11_payout_sinal.py` e `tests/analysis/test_payout_sinal.py` | 19 | `ecb09db2a45078466727e52ec4cceb2edb9e498744be96667fa42c2d18f34df2` |
| `tests/test_update1_item611_payout_runner_e2e.py -k 'test_t5_ or test_t6_'` | 2 | `d227eb8b08e578e24c303d9a626c5adabc2abcf2b612347eeb82f17a2e3d2b7e` |
| `tests/test_update1_item611_payout_runner_e2e.py -k 'test_t8_ or test_t9_'` | 2 | `71c930d1fe8f2675f871fba4cba2fcc36c26b83aad0f8fab06d6b37c9764024b` |
| `tests/test_item11_payout_centavos.py` | 3 | `7fe8874c455d2504174f5b5c6b4ce5e7995ae627d090f44b77eac08243fd4351` |

Os casos de centavos passam pelo registro do runner com SQLite em memória: stake 0,95 e payout 1,76 ficam dentro, 1,75 fica fora, e o caso 0,37/0,20 fica exatamente na tolerância de 0,05 e não gera divergência. O limiar e o código de produção não mudaram.

Os casos do gate de confiança do item 6 não foram contados. A análise do journal DEMO real fica pendente do export que confirme a origem, com amostra e exclusões registradas. Não é aceite integrado no PC, demonstração de divergência em conta real ou decisão de introduzir veto.
