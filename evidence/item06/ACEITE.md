# Item 6: payout cotado e confiança exigida

Modo: DEMO simulado, sem conta real, rede externa ou uso do PC de operação. Prova na main `312c54a31464f97a0ca625d53db63abde8081d0b`, checkout limpo e somente leitura. A fiação no runner entrou na [PR #235](https://github.com/Fabiuu/Omni-Day-Trade/pull/235), squash `2a6586ae1c0e5b79d71e4e69b1df67ebadaee7fb`.

## O que o recorte prova

- No cenário com o gate ligado, confiança bruta abaixo da exigida pelo payout cotado registra a recusa e não envia BUY ao transporte simulado. Acima da exigida, o cenário positivo envia BUY simulado com as outras condições satisfeitas.
- O piso e o payout cotado observados no teste chegam ao cálculo da confiança. Com a flag desligada no teste, o cenário preserva o comportamento legado. Sem confiança disponível, o gate só registra `payout_conf_ausente`: não presume valor nem veta. A possível mudança de comportamento em ligação com o item 11 requer decisão separada.
- Os testes de configuração e do cálculo cobrem entradas inválidas e a relação entre payout e confiança. O recorte não altera stake, defaults nem proteções.

## Prova offline

Python 3.13, namespace sem rede e evidência fora do checkout. Três lotes concluídos com `EXIT=0`, total de 42 casos distintos, zero falhas, erros ou skips.

| Recorte | Casos | SHA-256 do JUnit |
| --- | ---: | --- |
| `test_update1_payout_confianca.py` e `test_forex_payout_config.py` | 37 | `b6edef5eefb99d01bfa575d59a031e78ab452627482bd7feac7ecac49f0a1bec` |
| `test_update1_item611_payout_runner_e2e.py -k 'test_t1_ or test_t2_'` | 2 | `70a85c361098334dce3658646668d5589aa886d06083024aba0dfd23fc99d2bd` |
| `test_update1_item611_payout_runner_e2e.py -k 'test_t3_ or test_t4_ or test_t7_'` | 3 | `77977ef7fab4d9364463f28a90eec4b44fd1913a3e504a539f15b5411f6d43be` |

Os casos não selecionados do arquivo compartilhado não foram contados nem marcados como skips. Este aceite não cobre a divergência entre payout cotado e comprado (item 11), o impacto no PC, desempenho de uma sessão integrada ou mudanças de defaults posteriores.
