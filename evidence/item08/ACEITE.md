# Item 8: borda em fases, reserva e despacho

Modo: DEMO simulado, sem conta real, sem rede externa e sem usar o PC de operação. O recorte abaixo foi executado em checkout limpo na main `312c54a31464f97a0ca625d53db63abde8081d0b`; não é resultado da CI deste documento.

## Implementação e escopo

- [#238](https://github.com/Fabiuu/Omni-Day-Trade/pull/238) ligou reserva e despacho por fases na borda de múltiplos pares. [#259](https://github.com/Fabiuu/Omni-Day-Trade/pull/259) registrou testes simulados de proposta e intent antigas e interrupção por recusa da API.
- [#366](https://github.com/Fabiuu/Omni-Day-Trade/pull/366) fixou o relógio monotônico compartilhado no harness e adicionou guarda contra reentrada na lista de exceções, sem mudar motor ou caminho de conta. Sua [suite oficial](https://github.com/Fabiuu/Omni-Day-Trade/actions/runs/48740305010) teve 14.175 testes, B=0 e 8 skips no head `03ff1200288aefeb8d53f0dfa0835a4f28a3f331`. É prova separada do recorte abaixo.
- O recorte verifica ordem de A0/A1/B com relógio real de processo em testes de fases, controles de múltiplos pares e caminho legado de um contrato. Na recusa simulada que não é de tempo, os testes verificam a interrupção do restante da borda, sem deixar intent pendente. Os cenários do runner usam transporte simulado, não ordens na corretora.

## Prova dirigida

Python 3.13, namespace sem rede e checkout somente leitura. `EXIT=0`, 25 casos únicos, zero falhas, zero erros e zero skips. JUnit SHA-256 `b7c197f6bf7739d25d2d4ff23daace7cc96a7f991fae696e18bf7e7c232c8c53`.

| Arquivo | Casos |
| --- | ---: |
| `tests/test_item8_borda_fases_ordem.py` | 7 |
| `tests/test_item8_checker_dry_multipar.py` | 4 |
| `tests/test_item8_multi_recusa_api.py` | 3 |
| `tests/test_item8_um_contrato_legado.py` | 3 |
| `tests/test_i284_guard_relogio_fake_sem_monotonic.py` | 8 |

Os oito cenários do arquivo E2E pesado não foram somados aos 25; o arquivo foi exercitado na suite oficial da #366. Não é teste integrado no PC de operação, latência de corretora, nem garantia de taxa de acerto ou de execução de ordens DEMO fora do harness.

## Validação integrada em DEMO ainda pendente

No PC de operação, após autorização para o ensaio, conferir no log do runner a ordem das fases e os horários em uma borda com múltiplos pares. Quando houver casos observáveis, reconciliar reservas e despachos com intents e recibos confirmados, verificar o limite de exposições e documentar se uma recusa encerrou o restante da borda sem envio adicional ou intent pendente. Não provocar recusa ou executar ordens só para completar este documento. Se algum cenário não ocorrer, marque-o como não observado, sem aprovar por analogia com a fixture. A operação e a autorização de conta REAL ficam fora deste aceite.
