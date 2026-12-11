# Item 12: calibração de confiança e estabilidade

Modo: DEMO simulado, sem rede externa, conta real ou uso do PC de operação. Recorte na main `8240d3801cd613ffbc0778dd980dce4f496f3848`, em checkout limpo e somente leitura. Relatório com fixture sintética em [#365](https://github.com/Fabiuu/Omni-Day-Trade/pull/365); apresentação do indicador no painel em [#301](https://github.com/Fabiuu/Omni-Day-Trade/pull/301), fora do recorte de testes deste documento.

O recorte exercita o mapa isotônico, a avaliação de estabilidade e o relatório por faixa e por agente com contagem e intervalo de Wilson. A análise não estima mapa/veredito com menos de 100 observações elegíveis; a checagem split-half exige pelo menos 200. A fixture sintética não representa precisão do motor no PC nem permite concluir se a confiança observada está calibrada na operação.

## Prova offline

Python 3.13, namespace sem rede e JUnit fora da árvore. `EXIT=0`, 23 casos, zero falhas, erros ou skips. SHA-256 do JUnit: `352c38d7a7c3b79120f8733451e7fc68472c13f3986253a74b04ab99e69555c9`.

| Arquivo | Casos |
| --- | ---: |
| `tests/test_update1_calibracao_confianca.py` | 7 |
| `tests/test_update1_item12_calibracao_estavel.py` | 10 |
| `tests/analysis/test_calibracao_confianca.py` | 6 |

O journal DEMO do PC ainda precisa ser recebido com origem verificável. Quando disponível, registrar o SHA do export, o período e os denominadores e exclusões antes de interpretar resultados por faixa/agente. Sem amostra suficiente, manter o resultado como inconclusivo. Nenhum dado pessoal, configuração ou flag foi alterado para esta prova.

## Complemento a avaliar no relatório do journal

O relatório atual já avisa sobre amostra global abaixo de 100 e mostra `n` e Wilson por faixa. Não tem ECE/Brier nem aviso separado para split-half abaixo de 200 ou para faixa/agente pequeno. Proposta de análise, não implementada neste aceite: por faixa, informar `n`, o erro absoluto entre confiança média e frequência observada (componente da ECE), seu peso no ECE global e o Brier médio dos eventos da faixa. Preservar o alerta abaixo de 100 observações globais para o mapa e abaixo de 200 para a comparação das metades. Para faixa ou agente, mostrar a contagem e confirmar o mínimo com o titular antes de emitir veredito; não aplicar automaticamente os mínimos globais a cada faixa. Faixas vazias não recebem score. Nenhuma métrica observada no journal do PC foi calculada.
