# Item 10: histórico no ranking só com amostra mínima

Modo: DEMO simulado, sem conta real, rede externa ou uso do PC de operação. Código verificado no checkout limpo `7dd7c983a3c6d267533ab7a1fc286e0046a65cad`. Implementação [#203](https://github.com/Fabiuu/Omni-Day-Trade/pull/203), fiação do ciclo [#218](https://github.com/Fabiuu/Omni-Day-Trade/pull/218).

No recorte isolado, o ranking mantém neutro o histórico com menos de 30 observações válidas. Um par com uma derrota tem a mesma posição que um sem histórico. Com 30 observações e taxa válida, o teste confirma que a métrica entra no ranking. Um valor inválido não inventa histórico. A sombra por par e hora do [item 3](../item03/ACEITE.md) continua distinta da regra de ranking: marca e registra sem veto ou reordenação.

## Prova offline compartilhada

Python 3.13, namespace sem rede, checkout somente leitura e saídas fora da árvore. `EXIT=0`, 36 casos únicos, 0 falhas, 0 erros e 0 skips. SHA-256 do JUnit: `3a5326a3e6eb5c92f854ae91033b9c506f506bac50c029fe1258a39606ff6b2e`.

| Arquivo | Casos |
| --- | ---: |
| `tests/test_fiacao_item3_10_sombra.py` | 7 |
| `tests/test_par_hora_sombra_ciclo.py` | 7 |
| `tests/test_update1_item3_10_amostra_minima.py` | 14 |
| `tests/test_update1_par_hora_bloqueio.py` | 8 |

```sh
PYTEST_BLOCK_EXTERNAL_SOCKET=1 python -m pytest -q -p no:randomly \
  -p no:cacheprovider --junitxml="$SAIDA/item3-10.xml" \
  tests/test_fiacao_item3_10_sombra.py tests/test_par_hora_sombra_ciclo.py \
  tests/test_update1_item3_10_amostra_minima.py tests/test_update1_par_hora_bloqueio.py
```

É uma execução conjunta, não 36 testes adicionais por item. Não prova taxa observada, efeito na sessão integrada em DEMO ou mudanças de defaults posteriores.

## Limiar com memória persistida

Na revisão de motor `65af09fc0ac55e64bca97330837f457057a6ee49`, uma sonda offline com dois candidatos de mesmo payout confirmou a fronteira lendo a memória de pares em disco. EURUSD continuou atrás de AUDJPY com 29 fechamentos válidos; um fechamento com `win` não booleano não contou nem mudou a ordem. O 30º fechamento válido fez EURUSD passar para primeiro. Os fechamentos e feeds são sintéticos. A execução isolada teve 1 teste, zero falhas, erros ou skips (JUnit SHA-256 `4501da0d58abce293f398da5785dbd30503ea9d6bad01e7d44324098a7f2edad`). Não houve conexão com a corretora, alteração de defaults ou teste no PC.
