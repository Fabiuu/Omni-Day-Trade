# Item 21: aceite offline da sombra em volatilidade extrema

Modo: DEMO, sem conta real

Implementação já presente na main: toggle `demo96_vol_extrema_sombra` do Ajustes (relido a cada decisão, fail-closed, mudança registrada no journal com de->para) e gate no runner que, no perfil DEMO 96 com a faixa de volatilidade extrema do Raiden (`_banda96_vol`, fonte única), transforma a decisão CALL/PUT em sombra medida em vez de entrada. A parte de painel é da frente web. Este registro documenta o recorte executado, sem mudar o motor, os toggles, os testes ou a stake.

## Resultado

Na main `84a1e618b4613b23613de9932b37f51fc4724360`, o recorte deste item teve **15 testes únicos, EXIT 0, B=0 e zero skips**. JUnit conjunto dos quatro recortes (83 casos), SHA-256: `ccbed5a4b08341c5b21b5f7b0a8179188ce7d586d0c3049d3530fcb80a669cde`. Execução offline, com rede bloqueada.

## Prova de fiação no cycle-log

O runner executou offline com `--perfil-demo-96`, toggle `demo96_vol_extrema_sombra` ligado em fixture e `volatile` forçado no primeiro contexto. Uma decisão CALL virou sombra; o teste terminou `settled` em simulação, sem ordem real.

```json
{"approved": false, "candle_ancora_utc": 1000770.0, "candle_idade_s": 30.0, "candle_rx_utc": 1000767, "direction": "CALL", "gate_reason": "vol_extrema_sombra", "pid": 52745, "run_id": null, "symbol": "frxEURUSD", "tolerancia_1_candle": "nao", "ts_epoch": 1000770}
```

## Nodeids dos 15 casos

- `tests/test_update1_itens_1_21_ajustes.py::test_config_local_host_loopback_ok`
- `tests/test_update1_itens_1_21_ajustes.py::test_config_local_host_obrigatorio_sem_default`
- `tests/test_update1_itens_1_21_ajustes.py::test_config_local_recusa_host_fora_de_loopback`
- `tests/test_update1_itens_1_21_ajustes.py::test_diff_toggles_so_o_que_mudou`
- `tests/test_update1_itens_1_21_ajustes.py::test_entry_recusa_0000_pelo_caminho_do_painel`
- `tests/test_update1_itens_1_21_ajustes.py::test_faixa_vol_extrema_e_a_do_raiden`
- `tests/test_update1_itens_1_21_ajustes.py::test_painel_recusa_host_fora_de_loopback`
- `tests/test_update1_itens_1_21_ajustes.py::test_preferencias_aceitam_os_2_toggles`
- `tests/test_update1_itens_1_21_ajustes.py::test_runner_banda96_vol_extrai_do_contexts`
- `tests/test_update1_itens_1_21_ajustes.py::test_runner_journal_falha_nunca_derruba`
- `tests/test_update1_itens_1_21_ajustes.py::test_runner_journal_registra_mudanca_de_toggle`
- `tests/test_update1_itens_1_21_ajustes.py::test_toggles_ausentes_caem_off`
- `tests/test_update1_itens_1_21_ajustes.py::test_toggles_json_invalido_cai_off`
- `tests/test_update1_itens_1_21_ajustes.py::test_toggles_ligados`
- `tests/test_update1_itens_1_21_ajustes.py::test_toggles_tipo_errado_cai_off_no_item`

O recorte não substitui validação integrada ou suíte completa. Não houve conexão com corretora, ordem real ou teste no PC.
