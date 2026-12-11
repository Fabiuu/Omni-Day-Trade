# Item 12: calibração de confiança e estabilidade (aceite offline)

Modo: DEMO simulado, sem conta real, rede externa ou uso do PC de operação.

Código verificado em `df1fe1e20970ea4bd594e26b359c99360e462153`, em checkout limpo. O relatório de calibração com fixture sintética entrou na [PR #365](https://github.com/Fabiuu/Omni-Day-Trade/pull/365); o ECE/Brier por faixa e os avisos de amostra mínima entraram na [PR #377](https://github.com/Fabiuu/Omni-Day-Trade/pull/377). Este registro não altera o código, os defaults ou a configuração do runner.

## O que foi verificado

- O relatório mede a confiança prevista contra a taxa de acerto real por faixa de confiança e por agente, com n e intervalo de Wilson 95%.
- O mapa isotônico e o veredito exigem pelo menos 100 observações elegíveis; a comparação split-half exige pelo menos 200. Abaixo disso, o relatório registra `amostra_insuficiente`, sem mapa/veredito.
- Por faixa, o relatório informa ECE (`|confiança média − taxa de acerto real| × (n_faixa / n_total)`) e Brier (média de `(p − y)²` na faixa), além do ECE e do Brier globais. Faixas vazias ficam `None`, sem score.
- Os avisos de amostra mínima distinguem `amostra_insuficiente_mapa` (n < 100, sem mapa/veredito) de `amostra_insuficiente_split_half` (n < 200). Com N ≥ 200, o relatório registra "Nenhum aviso."
- A fixture sintética não representa precisão do motor no PC nem permite concluir se a confiança observada está calibrada na operação.

## Prova

Python 3.12.3, dependências do repositório, namespace sem rede (`PYTEST_BLOCK_EXTERNAL_SOCKET=1`) e checkout somente leitura. JUnit fora da árvore. `EXIT=0`, 28 casos únicos, 0 falhas, 0 erros e 0 skips. SHA-256 do JUnit: `de1882b9439cb7fee0e4897f24a23559024238ff7db52ddbf7c171abcf73e75b`.

| Arquivo | Casos |
| --- | ---: |
| `tests/test_update1_calibracao_confianca.py` | 7 |
| `tests/test_update1_item12_calibracao_estavel.py` | 10 |
| `tests/analysis/test_calibracao_confianca.py` | 11 |

```sh
PYTEST_BLOCK_EXTERNAL_SOCKET=1 python -m pytest -q -p no:randomly \
  -p no:cacheprovider --junitxml="$SAIDA/item12.xml" \
  tests/test_update1_calibracao_confianca.py \
  tests/test_update1_item12_calibracao_estavel.py \
  tests/analysis/test_calibracao_confianca.py
```

Os mesmos 28 casos passam na suíte completa da [PR #377](https://github.com/Fabiuu/Omni-Day-Trade/pull/377), head `df1fe1e`, com full e dry verdes, JUnit B=0, LOST=0 e ADDED=5 (os 5 testes novos do relatório).

O resultado prova o recorte offline, não a calibração observada em uma sessão no PC de operação. O journal DEMO do PC ainda precisa ser recebido com origem verificável. Quando disponível, registrar o SHA do export, o período e os denominadores e exclusões antes de interpretar resultados por faixa/agente. Sem amostra suficiente, manter o resultado como inconclusivo. Nenhum dado pessoal, configuração ou flag foi alterado para esta prova.
