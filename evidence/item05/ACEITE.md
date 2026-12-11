# Item 5: pesos por par pelo scorecard (aceite offline)

Modo: DEMO simulado, sem conta real, rede externa ou uso do PC de operação.

Código verificado em `7dd7c983a3c6d267533ab7a1fc286e0046a65cad`, em checkout limpo. O multiplicador por par entrou na [PR #204](https://github.com/Fabiuu/Omni-Day-Trade/pull/204); a fiação no runner entrou na [PR #223](https://github.com/Fabiuu/Omni-Day-Trade/pull/223), squash `5970625eb8b313b6fd3bbf6eaac2e1e74fbc4940`. Este registro não altera o código, os defaults ou a configuração do runner.

## O que foi verificado

- O scorecard separa contextos e agentes, exclui evidência futura, votos não elegíveis, resultados anulados e operações sem payout válido. O adaptador cruza liquidações do journal e votos por contrato, na mesma conta.
- Com a flag de aprendizado desligada no teste, o runner não chama o scorecard. Com a flag ligada e sem evidência, a saída do cenário permanece byte a byte igual; erro do módulo retorna os pesos de entrada. A guarda da fiação confirma a chamada depois do ajuste numérico e antes da preparação numérica.
- Com evidência, a composição usa `peso_base * sqrt(multiplicador)` e limita o peso a `[0,5; 2,0]`. O piso ativo do multiplicador é `0,5`; o piso do scorecard de sombra continua `0,25`. O teste de composição impede aplicar duas vezes a mesma adaptação.

## Prova

Python 3.13, dependências do repositório, namespace sem rede e checkout somente leitura. JUnit e temporários fora da árvore. `EXIT=0`, 47 casos únicos, 0 falhas, 0 erros e 0 skips. SHA-256 do JUnit: `2895ff0286f94701b0f6c2357af8cb0fd2a5ef58c5cad1117afe1d6a5738a807`.

| Arquivo | Casos |
| --- | ---: |
| `tests/test_138_evidence_scorecard.py` | 11 |
| `tests/test_fiacao_item5_peso_scorecard_runner.py` | 11 |
| `tests/test_update1_item5_peso_scorecard.py` | 14 |
| `tests/test_update1_item5_pesos_agentes.py` | 11 |

```sh
PYTEST_BLOCK_EXTERNAL_SOCKET=1 python -m pytest -q -p no:randomly \
  -p no:cacheprovider --junitxml="$SAIDA/item5.xml" \
  tests/test_138_evidence_scorecard.py \
  tests/test_fiacao_item5_peso_scorecard_runner.py \
  tests/test_update1_item5_peso_scorecard.py \
  tests/test_update1_item5_pesos_agentes.py
```

O resultado prova o recorte offline, não o peso aplicado em uma sessão no PC de operação, o desempenho dos agentes ou a taxa de acerto observada. Não inclui download de candles nem altera os testes de aceite integrado em DEMO.
