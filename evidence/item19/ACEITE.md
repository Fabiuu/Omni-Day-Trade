# Item 19: aceite offline da revisão semanal

Modo: DEMO, sem conta real

Implementação já presente na main em `engine/data/revisao_semanal.py`, chamada pelo runner via `_revisao_semanal_talvez`: no domingo gera o relatório da semana no journal (`kind='revisao_semanal'`), marca a semana em `engine_state` (re-run na mesma semana é no-op) e alerta no status se a semana anterior fechou sem relatório. A revisão só lê e propõe; nunca aplica nada. Este registro documenta o recorte executado, sem mudar o motor, os testes ou a stake.

## Resultado

Na main `84a1e618b4613b23613de9932b37f51fc4724360`, o recorte deste item teve **15 testes únicos, EXIT 0, B=0 e zero skips**. JUnit conjunto dos quatro recortes (83 casos), SHA-256: `ccbed5a4b08341c5b21b5f7b0a8179188ce7d586d0c3049d3530fcb80a669cde`. Execução offline, com rede bloqueada.

## Prova de fiação no cycle-log e no journal

O runner completo rodou offline com o relógio simulado em um domingo no horário de Brasília e operações DEMO de fixture no diretório de trabalho. Gerou um relatório e gravou o evento correspondente no próprio `cycle-log.jsonl`.

```json
{"approved": false, "gate_reason": "revisao_semanal", "pid": 52734, "run_id": null, "symbol": null, "ts_epoch": 1796569170}
```

Payload gravado no journal SQLite (`kind=revisao_semanal`):

```json
{"semana": "2026-W49", "relatorio": {"periodo": {"ini": 1795964370, "fim": 1796569170}, "ops": 2, "liquidadas": 2, "wins": 1, "breakeven": 0.5128205128205129, "sugestoes": [], "segmentos_fracos": [], "amostra_insuficiente": [{"par": "frxEURUSD", "hora_brt": 12, "n": 2}], "acerto": 0.5, "lucro": -0.050000000000000044, "estado": "ok"}}
```

## Nodeids dos 15 casos

- `tests/test_revisao_semanal_wiring.py::test_conteudo_identico_a_consulta_direta`
- `tests/test_revisao_semanal_wiring.py::test_domingo_gera_relatorio_e_marca`
- `tests/test_revisao_semanal_wiring.py::test_falha_injetada_nao_sobe_e_nao_marca`
- `tests/test_revisao_semanal_wiring.py::test_mesma_semana_e_noop_e_fora_de_domingo_nao_roda`
- `tests/test_revisao_semanal_wiring.py::test_replay_explicito_e_noop_e_vivo_atrasado_gera`
- `tests/test_revisao_semanal_wiring.py::test_segunda_sem_relatorio_alerta_uma_vez`
- `tests/test_update1_revisao_semanal.py::test_amostra_menor_que_30_nunca_sugere`
- `tests/test_update1_revisao_semanal.py::test_breakeven_degenerado_vira_none`
- `tests/test_update1_revisao_semanal.py::test_fora_da_janela_nao_entra`
- `tests/test_update1_revisao_semanal.py::test_lixo_nas_ops_ignorado`
- `tests/test_update1_revisao_semanal.py::test_nunca_sugere_afrouxar`
- `tests/test_update1_revisao_semanal.py::test_segmento_bom_nao_sugere`
- `tests/test_update1_revisao_semanal.py::test_semana_sem_dados_marcada`
- `tests/test_update1_revisao_semanal.py::test_sugestao_aperto_com_30_ops_e_2pp`
- `tests/test_update1_revisao_semanal.py::test_totais_e_acerto`

O recorte não substitui validação integrada ou suíte completa. Não houve conexão com corretora, ordem real ou teste no PC.
