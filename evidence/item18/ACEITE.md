# Item 18: aceite offline da medição da força do dólar

Modo: DEMO, sem conta real

Implementação já presente na main em `engine/data/dolar_contexto_medicao.py`, importada pelo runner (`mede_dolar_contexto`, flag `ODT_DOLAR_AMPLO_MEDICAO` ligada por padrão, `0` desliga). Medição pura: USD do provider + dólar amplo do Fed (série FRED DTWEXBGS diária via cache stooq, rótulo `dolar_amplo_fed`, não é o DXY). Só journal, auditoria e exibição; zero voto. Este registro documenta o recorte executado, sem mudar o motor, a flag, os testes ou a stake.

## Resultado

Na main `84a1e618b4613b23613de9932b37f51fc4724360`, o recorte deste item teve **13 testes únicos, EXIT 0, B=0 e zero skips**. JUnit conjunto dos quatro recortes (83 casos), SHA-256: `ccbed5a4b08341c5b21b5f7b0a8179188ce7d586d0c3049d3530fcb80a669cde`. Execução offline, com rede bloqueada.

## Prova de fiação no cycle-log

Com cache diário do stooq simulado no diretório de trabalho e rede bloqueada, o runner registrou `dolar_contexto` com `dolar_amplo_fed`. São dados de teste, não cotação de mercado.

```json
{"approved": false, "candle_ancora_utc": 1000770.0, "candle_idade_s": 30.0, "candle_rx_utc": 1000767, "cycle_id": null, "dolar_contexto": {"dolar_amplo_fed": {"data": "2026-12-10", "fonte": "FRED DTWEXBGS (diario)", "idade_s": 49704, "valor": 99.87}}, "gate_reason": "dolar_contexto", "pid": 52723, "run_id": null, "symbol": null, "tolerancia_1_candle": "nao", "ts_epoch": 1000770}
```

## Nodeids dos 13 casos

- `tests/test_update1_item18_dolar_contexto.py::test_dolar_amplo_cobre_fds_e_feriado_simples`
- `tests/test_update1_item18_dolar_contexto.py::test_dolar_amplo_velho_demais_cai_fora`
- `tests/test_update1_item18_dolar_contexto.py::test_flag_default_ligada`
- `tests/test_update1_item18_dolar_contexto.py::test_flag_desliga_com_zero`
- `tests/test_update1_item18_dolar_contexto.py::test_flag_invalida_cai_ligada_com_erro`
- `tests/test_update1_item18_dolar_contexto.py::test_hook_com_cache_le_sem_escrever_e_sem_rede`
- `tests/test_update1_item18_dolar_contexto.py::test_hook_sem_rede_e_sem_escrita_em_work`
- `tests/test_update1_item18_dolar_contexto.py::test_medicao_completa_com_fonte_e_idade`
- `tests/test_update1_item18_dolar_contexto.py::test_nunca_levanta`
- `tests/test_update1_item18_dolar_contexto.py::test_override_nao_muda_limite_da_borda`
- `tests/test_update1_item18_dolar_contexto.py::test_sem_as_duas_none_esconde`
- `tests/test_update1_item18_dolar_contexto.py::test_sem_dolar_amplo_omite_a_parte`
- `tests/test_update1_item18_dolar_contexto.py::test_sem_usd_omite_a_parte`

O recorte não substitui validação integrada ou suíte completa. Não houve conexão com corretora, ordem real ou teste no PC.
