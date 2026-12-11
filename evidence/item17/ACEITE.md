# Item 17: aceite offline do peso por regime no aprendizado

Modo: DEMO, sem conta real

Implementação já presente na main pelas PRs #212 (módulo de peso por regime), #225 (fiação no runner, flag `ODT_APRENDIZADO_LLM` desligada por padrão) e #311 (Patch 2: campo `regime` no cycle-log, só observabilidade, zero influência na decisão). Este registro documenta o recorte executado, sem mudar o motor, a flag, os testes ou a stake.

## Resultado

Na main `84a1e618b4613b23613de9932b37f51fc4724360`, o recorte deste item teve **40 testes únicos, EXIT 0, B=0 e zero skips**. JUnit conjunto dos quatro recortes (83 casos), SHA-256: `ccbed5a4b08341c5b21b5f7b0a8179188ce7d586d0c3049d3530fcb80a669cde`. Execução offline, com rede bloqueada.

## Prova de fiação no cycle-log

O runner executou offline com o feed e o broker simulados. O teste substituiu `dry._fake_contexts` apenas para forçar `regime` no contexto: não muda o código do runner nem testa a classificação do mercado. O horário UTC da execução está abaixo; `ts_epoch` é o relógio simulado do teste.

`trend` (2026-12-10T13:47:39Z a 2026-12-10T13:47:58Z). Comando: `python -m pytest -q -p no:cacheprovider -o addopts= test_prova_2regimes.py::'test_cycle_log_regime_vivo[trend]'` (o arquivo de prova foi executado fora do repositório, sem rede).

```json
{"approved": true, "candle_ancora_utc": 1000770.0, "candle_idade_s": 30.0, "candle_rx_utc": 1000767, "cycle_id": "frxEURUSD:1000740:1000800", "direction": "CALL", "gate_reason": "dispatch_timing", "idade_intent_s": 0.5, "idade_proposal_s": 3.346, "motivo_guarda": "ok", "n_borda": 2, "ordem_borda": 0, "pid": 52699, "regime": "trend", "run_id": null, "symbol": "frxEURUSD", "tolerancia_1_candle": "nao", "ts_epoch": 1000800}
```

`sideways` (2026-12-10T13:47:58Z a 2026-12-10T13:48:17Z). Comando: `python -m pytest -q -p no:cacheprovider -o addopts= test_prova_2regimes.py::'test_cycle_log_regime_vivo[sideways]'` (o arquivo de prova foi executado fora do repositório, sem rede).

```json
{"approved": true, "candle_ancora_utc": 1000770.0, "candle_idade_s": 30.0, "candle_rx_utc": 1000767, "cycle_id": "frxEURUSD:1000740:1000800", "direction": "CALL", "gate_reason": "dispatch_timing", "idade_intent_s": 0.5, "idade_proposal_s": 3.346, "motivo_guarda": "ok", "n_borda": 2, "ordem_borda": 0, "pid": 52712, "regime": "sideways", "run_id": null, "symbol": "frxEURUSD", "tolerancia_1_candle": "nao", "ts_epoch": 1000800}
```

## Nodeids dos 40 casos

- `tests/test_fiacao_item17_peso_regime_runner.py::test_ast_chamada_logo_apos_scorecard_e_antes_de_prep_numerico`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_ast_flag_e_a_primeira_guarda_da_funcao`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_composicao_com_scorecard_ja_aplicado_respeita_clamp`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_composicao_sqrt_sobre_peso_do_scorecard`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_falha_do_modulo_devolve_pesos_originais[_aplica_peso_regime]`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_falha_do_modulo_devolve_pesos_originais[_decisoes_regime]`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_flag_off_identico_e_sem_chamada`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_flag_on_abaixo_da_amostra_minima_identico`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_flag_on_com_evidencia_do_runner_sobe_peso_vezes_sqrt_mult`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_flag_on_sem_evidencia_identico`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_golden_ciclo_flag_off_nao_toca_o_regime`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_golden_ciclo_flag_on_sem_evidencia_igual_ao_off`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_ponta_a_ponta_regime_vem_do_contexts_real_do_runner`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_regime_ausente_ou_invalido_nao_le_o_journal[None]`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_regime_ausente_ou_invalido_nao_le_o_journal[contexts1]`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_regime_ausente_ou_invalido_nao_le_o_journal[contexts2]`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_regime_ausente_ou_invalido_nao_le_o_journal[contexts3]`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_regime_ausente_ou_invalido_nao_le_o_journal[contexts4]`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_regime_ausente_ou_invalido_nao_le_o_journal[contexts5]`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_regime_ausente_ou_invalido_nao_le_o_journal[contexts6]`
- `tests/test_fiacao_item17_peso_regime_runner.py::test_regime_do_ciclo_diferente_do_gravado_identico`
- `tests/test_item17_regime_cycle_log.py::test_linhas_de_decisao_emitem_regime_resolvido_fora_do_pause_gate`
- `tests/test_item17_regime_cycle_log.py::test_regime_fora_das_linhas_do_golden`
- `tests/test_item17_regime_cycle_log.py::test_regime_na_allowlist_do_log_cycle`
- `tests/test_update1_item17_peso_regime.py::test_adaptador_banco_vazio_e_contexto_invalido`
- `tests/test_update1_item17_peso_regime.py::test_adaptador_junta_journal_e_voto_com_regime`
- `tests/test_update1_item17_peso_regime.py::test_adaptador_payout_invalido_fica_fora`
- `tests/test_update1_item17_peso_regime.py::test_adaptador_perda_e_void`
- `tests/test_update1_item17_peso_regime.py::test_adaptador_regime_invalido_fica_fora`
- `tests/test_update1_item17_peso_regime.py::test_adaptador_voto_sem_op_e_par_divergente_ficam_fora`
- `tests/test_update1_item17_peso_regime.py::test_agregacao_regime_conhecido_sobe_e_outro_fica`
- `tests/test_update1_item17_peso_regime.py::test_agregacao_sem_amostra_neutro`
- `tests/test_update1_item17_peso_regime.py::test_agregacao_sem_par_soma_os_pares`
- `tests/test_update1_item17_peso_regime.py::test_agregacao_voto_rejeitado_nao_conta`
- `tests/test_update1_item17_peso_regime.py::test_composicao_fail_closed`
- `tests/test_update1_item17_peso_regime.py::test_composicao_media_geometrica_sem_contagem_dupla`
- `tests/test_update1_item17_peso_regime.py::test_composicao_sem_evidencia_nao_muda`
- `tests/test_update1_item17_peso_regime.py::test_composicao_sem_regime_byte_identico`
- `tests/test_update1_item17_peso_regime.py::test_composicao_sobe_e_desce_com_clamp`
- `tests/test_update1_item17_peso_regime.py::test_piso_ativo_e_meio_e_nao_um_quarto`

O recorte não substitui validação integrada ou suíte completa. Não houve conexão com corretora, ordem real ou teste no PC. O peso por regime no cycle-log real do PC fica para o ensaio integrado final.
