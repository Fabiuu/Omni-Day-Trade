# Item 14: aceite offline da sombra em mercado lateral

Modo: DEMO simulado, sem conta real.

## O que foi validado

No cenário do item 14, o sinal válido em `sideways`, não forçado, com confiança efetiva em `[0,55; 0,65)` vai para `mercado_lateral_sombra` antes da seleção de entradas. Fica registrado sem envio ou stake e não ocupa perna nem vaga. As duas regressões cobrem a disputa pela mesma perna e pelo teto de três. O contrato e os casos de teste estão em `evidence/item14/`.

| Evidência | Revisão executada | Resultado |
| --- | --- | --- |
| Recorte original de regra e integração com o runner | `560b1cc0494227ae430da2783093dd4abaeb6495` | 23 testes, B=0, zero skips. Este é o recorte original; os casos de disputa do contrato são distintos. |
| Implementação e evidência da #329 | Head CI `4ef949fb89954a4d92e42a5131787193e8759787`; squash na main `755b106dc81d280f63807dfb623d252aa4ad5036` | JUnit oficial: 13.995 únicos, B=0, LOST=0, NEW=0, oito skips. |
| Coleta das duas regressões na CI pela #331 | Head CI `d0cd751fc16792018b3d342112a499b7028789a4`; squash na main `b95cfb58d192a86daa7422b95ed42b8cbfb14265` | JUnit oficial: 13.997 únicos, B=0, LOST=0, oito skips com as mesmas identidades da main de comparação. As duas adições foram `[perna]` e `[teto-3]`. |
| Recorte posterior, ensaio curto em DEMO simulado e sem rede externa | Main `85805e0823351b3130b45b0bb06c45cc9d25bbc1` | EXIT 0, 23 testes, B=0, zero skips: 15 em `tests/test_update1_item14_lateral_sombra.py` e 8 em `tests/test_item14_fiacao_runner.py`. |

Os dois casos de disputa da #331 são `test_sombra_lateral_nao_bloqueia_tendencial_valido[perna]` e `test_sombra_lateral_nao_bloqueia_tendencial_valido[teto-3]`, coletados por `tests/test_update1_item14_disputa_sombra_ci.py`. JUnit oficial: [#329](https://github.com/Fabiuu/Omni-Day-Trade/actions/runs/48538920255) e [#331](https://github.com/Fabiuu/Omni-Day-Trade/actions/runs/48553783651).

## Pendente

Sessão contínua em DEMO no PC, integração com a corretora e medição da proporção de sinais em sombra em mercados laterais e tendenciais nessa sessão. O ensaio offline não comprova esses pontos.
