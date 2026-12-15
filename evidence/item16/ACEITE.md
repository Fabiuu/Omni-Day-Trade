# Item 16: aceite offline da exposição direcional por moeda

Modo: DEMO, sem conta real

Implementação já presente na main pela PR #333 (squash `84a1e618b4613b23613de9932b37f51fc4724360`, head `3f4d94e0db0e97741b801b12f69eb808cd78e3bb`). Este registro documenta evidências já obtidas, sem mudar o motor, a flag, os testes ou a stake.

## Resultado

Validado na CI da #333, no head `3f4d94e0`: suíte oficial com **14.003 testes únicos, B=0, LOST=0, NEW=6**, com as mesmas oito identidades de skip da main anterior. Os 45 testes de recorte do item 16 passaram, incluindo seis de relay e dez de runner.

Neste registro, sem repetir a suíte oficial, os dois arquivos abaixo foram executados isoladamente num clone da main `85805e0823351b3130b45b0bb06c45cc9d25bbc1`, sem isolamento de rede verificado, com **29 testes únicos, EXIT 0, B=0 e zero skips**. Entre `84a1e618` e esse SHA só mudam arquivos de documentação (#334). Os testes de relay e de runner não foram reexecutados neste recorte; a evidência deles é a CI da #333.

- `tests/test_update1_item16_exposicao_moeda.py`: 23 testes do módulo `engine/storage/exposicao_moeda.py`: pinos de universo, fail-closed, flag desligada por padrão, e consistência entre as funções.
- `tests/test_update1_item16_reducao_parcial.py`: 6 testes de redução parcial: ordens opostas passam quando reduzem ou zeram a exposição, e são recusadas quando inverteriam a moeda; ordens opostas ainda pendentes contam na reserva.

## Pendente

Não houve conexão com corretora, ordem real, sessão DEMO contínua, teste no PC nem validação do painel. A flag opcional segue desligada. Este recorte não substitui validação integrada.

## Nodeids dos 29 casos

- `tests/test_update1_item16_exposicao_moeda.py::test_pin_universo_25_pares`
- `tests/test_update1_item16_exposicao_moeda.py::test_pin_10_moedas`
- `tests/test_update1_item16_exposicao_moeda.py::test_pin_pares25_dry3`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_moeda_1_call_bloqueia_gbpusd`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_moeda_2_put_bloqueia_usdchf`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_moeda_3_put_passa_opostos_eur`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_moeda_4_call_bloqueia_eurgbp`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_moeda_5_call_passa_gbp_oposto`
- `tests/test_update1_item16_exposicao_moeda.py::test_liquidado_libera_moeda`
- `tests/test_update1_item16_exposicao_moeda.py::test_falha_leitura_recusa`
- `tests/test_update1_item16_exposicao_moeda.py::test_contas_nunca_somam`
- `tests/test_update1_item16_exposicao_moeda.py::test_simbolo_fora_universo`
- `tests/test_update1_item16_exposicao_moeda.py::test_flag_default_off`
- `tests/test_update1_item16_exposicao_moeda.py::test_flag_liga`
- `tests/test_update1_item16_exposicao_moeda.py::test_flag_desliga`
- `tests/test_update1_item16_exposicao_moeda.py::test_flag_invalida`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_atual_mapa_abertas`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_atual_vazia_sem_abertas`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_atual_soma_e_zera`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_atual_contas_nunca_somam`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_atual_liquidada_nao_conta`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_atual_falha_leitura_none`
- `tests/test_update1_item16_exposicao_moeda.py::test_exposicao_atual_consistente_com_verifica`
- `tests/test_update1_item16_reducao_parcial.py::test_ordem_oposta_so_passa_sem_inverter[reduz]`
- `tests/test_update1_item16_reducao_parcial.py::test_ordem_oposta_so_passa_sem_inverter[zera]`
- `tests/test_update1_item16_reducao_parcial.py::test_ordem_oposta_so_passa_sem_inverter[vira]`
- `tests/test_update1_item16_reducao_parcial.py::test_duas_ordens_abertas_admitem_reducao_parcial`
- `tests/test_update1_item16_reducao_parcial.py::test_ordens_opostas_pendentes_contam_na_reserva[segunda-zera]`
- `tests/test_update1_item16_reducao_parcial.py::test_ordens_opostas_pendentes_contam_na_reserva[segunda-inverte]`
