# Item 1: entradas forçadas e desempate em DEMO

Modo: DEMO simulado, sem conta real, sem rede externa e sem usar o PC de operação. Recorte executado na main `ce2cfc854431b2d49149321c4810ea5207983f16`, checkout limpo somente leitura. A análise de entradas forçadas com fixture sintética entrou na [#365](https://github.com/Fabiuu/Omni-Day-Trade/pull/365).

A prova dirigida cobre maioria, fallback quando não há voto e cinco cenários de desempate em três testes: CALL e PUT por confiança, CALL e PUT pelo TimeMachine no empate total e CALL no fallback com candle empatado. Se não houver sinal utilizável, o cenário não inventa direção. O teste do piso exige perfil elegível e todas as condições de payout previstas pelo caso. No relatório sintético, só decisão aprovada e identificada como forçada entra na contagem; o relatório separa stake, intervalo, par, hora, direção e resultados liquidados. O botão de entradas forçadas, o stake e o perfil ficam intocados.

## Prova offline

Python 3.13, namespace sem rede e JUnit fora da árvore. `EXIT=0`, 22 casos distintos, zero falhas, erros ou skips. SHA-256 do JUnit `252ed6e421c075ae9859cf93e37b2f982541a6f59842c02e4da971fbd91fe7ba`.

| Recorte | Casos |
| --- | ---: |
| `tests/test_v22x4_entrada_forcada_demo96.py` | 8 |
| `tests/test_v22x37a_fallback_forcado.py` | 9 |
| `tests/analysis/test_entradas_forcadas.py` | 4 |
| `tests/test_v22x3_piso_demo.py::test_override_exige_perfil_e_todos_abaixo` | 1 |

A fixture não mede frequência, stake, cadência ou resultado observados nas entradas do usuário. A cadência esperada é de 15 minutos. A cadência observada e os resultados liquidados no PC ficam pendentes de um export do journal com origem DEMO verificável. No export, registrar o período e o denominador sem misturar dados do PC com os cenários sintéticos. Este aceite offline não conclui o item no PC.
