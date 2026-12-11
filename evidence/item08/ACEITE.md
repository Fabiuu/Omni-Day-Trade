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

## Cadência sem votos no perfil DEMO 96

Recorte offline em `8976dec4c8afb68eae873e7f793db18b0abff052`, que contém a main `35990f991223f64daf4d75fc0b7e1eaf6a6e303f`. Broker, mercado, relógio e votos simulados, sem rede. Python 3.13.18 e websockets 17.4. Resultado: 11 testes passaram, zero falhas, erros ou skips, EXIT 0. Arquivos do recorte: `tests/test_item8_demo_cadencia.py` e `tests/test_v22x37zz17_no_quorum_sem_voto.py`. JUnit local SHA-256: `7bec09cba07bae50c143ace49e7cc3226fdbe66685260713a0e2c6409f1d7c59`.

| Borda simulada | Resultado observado |
| --- | --- |
| E | EURUSD votado cumpriu a janela; nenhuma compra sem votos adicional. |
| E+900 | EURUSD seguia ocupado. GBPUSD, próximo elegível no ranking da fixture, comprou sem quórum. |
| E+1800 | Exposição no teto no início; liberou antes do prazo da reserva. EURUSD comprou sem votos, sem aplicar piso de confiança. |
| E+2700 | Exposição permaneceu no teto. Motivos `exposicao_maxima_2` e `sem_reserva_valida_demo96` registrados, sem nova ordem. |

`test_cadencia_demo_quatro_bordas_sem_furar_teto` conferiu três envios no transporte simulado, exatamente nas três bordas elegíveis. `test_cadencia_demo_todos_ocupados_pula_e_retorna_na_borda_seguinte` provou o skip quando todos os pares elegíveis estavam ocupados e a retomada na borda seguinte após liberar um par. `test_sem_voto_escolhe_proximo_par_ranqueado_livre` verifica a seleção quando o melhor par está ocupado; `test_reavalia_vaga_no_tick_mas_nao_reserva_depois_de_e` cobre a reavaliação antes do prazo e o skip quando a vaga só abriria tarde demais.

Não há reserva depois de E nem despacho fora de E+0 a E+5s. Teto de três do plano multipar, limite de exposição, par ocupado, HALT e bloqueio de conta REAL nesta rota permanecem vigentes. Este recorte não substitui o JUnit oficial da PR nem o ensaio DEMO integrado e não demonstra execução em corretora.
