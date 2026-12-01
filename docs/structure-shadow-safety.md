# T86 — Segurança da Estrutura de Preço em Sombra

## Resumo

Este documento descreve a implementação de isolamento completo da análise de estrutura de preço (pivôs, FVGs, breaks) como **indicador de sombra** — ou seja, falhas no cálculo **nunca** bloqueiam indicadores, gates, decisão de risco ou execução. A estrutura é calculada, logada (`dl_structure`), e passada apenas para o medidor de confiança (`dl_confidence`), **não** para o contexto dos agentes ativos.

---

## Arquitetura

### 1. Isolamento no Orquestrador (`engine/orchestrator.py`)

```python
# T73: Price structure analysis (shadow indicator, no future look-ahead)
# Isolated try/except: failure must not prevent indicators/gates/base decision
price_structure = None
dashboard_data = []
try:
    price_structure = analyze_price_structure(candles)
    dashboard_data = events_to_dashboard(price_structure)
    self._log("dl_structure", { ... })
except Exception as exc:
    # Log structure error but continue with indicators/gates/decision
    self._log("dl_structure_error", {
        "symbol": symbol,
        "epoch": candles[-1].epoch,
        "error": str(exc),
    })
    # price_structure remains None, dashboard_data remains []
```

**Pontos-chave:**
- `price_structure` inicializado como `None` **antes** do try
- Bloco try/except **isolado** dos indicadores (`compute_indicators`, `detect_regime`)
- Em caso de erro: loga `dl_structure_error` e continua execução normal
- `price_structure` permanece `None`, não inventa estrutura vazia

### 2. Serialização JSON (`engine/signals/price_structure.py`)

```python
def price_structure_to_json(result: dict) -> dict:
    """Converte resultado de analyze_price_structure para formato JSON-serializável."""
    return {
        "pivots": [asdict(p) for p in result.get("pivots", [])],
        "fvgs": [asdict(f) for f in result.get("fvgs", [])],
        "breaks": [asdict(b) for b in result.get("breaks", [])],
    }
```

- Usa `dataclasses.asdict` para converter `SwingPivot`, `FVG`, `StructureBreak` em dicts puros
- Exportado em `__all__` para uso em `confidence.py`

### 3. Confidence Report (`engine/agents/confidence.py`)

```python
# Converte price_structure para formato JSON-serializável se presente
price_structure_json = None
if price_structure is not None:
    price_structure_json = price_structure_to_json(price_structure)

return ConfidenceReport(
    ...
    price_structure=price_structure_json,  # Sempre dict ou None
)
```

- Conversão feita **uma vez** no `compute_confidence` (antes de early returns)
- `ConfidenceReport.price_structure` sempre é `dict | None` serializável
- `log_confidence` passa direto para `DecisionLogger._log_journal("dl_confidence", payload)`

---

## Regras de Segurança (Hard Rules)

| Regra | Implementação |
|-------|---------------|
| **Falha de estrutura não bloqueia decisão** | Try/except isolado no orquestrador; indicadores em try separado |
| **Estrutura não vaza para agentes ativos** | `context` montado no orquestrador **não** inclui `price_structure` |
| **Sem lookahead futuro** | `analyze_price_structure(candles[:k])` usa apenas candles até `k-1` |
| **JSON serializável sempre** | `price_structure_to_json` + `dataclasses.asdict` em `compute_confidence` |
| **Log de erro explícito** | `dl_structure_error` kind no journal com símbolo, epoch, erro |
| **Shadow-only no confidence** | `price_structure` passado apenas para `compute_confidence` (não afeta score) |

---

## Fluxo de Dados

```
Candles
   │
   ├─▶ analyze_price_structure() ──▶ price_structure (dataclasses)
   │                                    │
   │                                    ├─▶ events_to_dashboard() ──▶ dashboard_data ──▶ dl_structure (journal)
   │                                    │
   │                                    └─▶ price_structure_to_json() ──▶ JSON dict ──▶ compute_confidence()
   │                                                                                   │
   │                                                                                   └─▶ ConfidenceReport ──▶ dl_confidence (journal)
   │
   └─▶ compute_indicators() ──▶ indicators
        │
        └─▶ detect_regime() ──▶ regime
             │
             └─▶ context (sem price_structure!) ──▶ agentes ATIVOS
```

---

## Testes (T86)

Arquivo: `tests/test_86_structure_shadow_safety.py`

| Teste | Objetivo |
|-------|----------|
| `test_price_structure_to_json_serializes_dataclasses` | Adapter converte dataclasses para dicts puros |
| `test_dl_confidence_with_non_empty_price_structure_serializes` | `dl_confidence` com estrutura não vazia serializa JSON |
| `test_structure_failure_does_not_block_base_decision` | Falha na estrutura não impede `compute_confidence` |
| `test_structure_failure_logs_dl_structure_error` | Erro loga `dl_structure_error` no journal |
| `test_price_structure_not_in_active_agents_context` | Contexto ativos não tem `price_structure` |
| `test_events_calculated_only_with_available_candles` | Sem lookahead: eventos só com candles disponíveis |
| `test_orchestrator_isolates_structure_failure` | Código do orquestrador tem isolamento correto |
| `test_confidence_report_with_none_price_structure` | `ConfidenceReport` funciona com `price_structure=None` |

---

## Como Rodar

```bash
# Testes específicos T86
/workspaces/OmniDayT/.venv/bin/python -m pytest tests/test_86_structure_shadow_safety.py -v

# Testes relacionados (price_structure, confidence, decision_logger)
/workspaces/OmniDayT/.venv/bin/python -m pytest tests/test_72_confidence.py tests/test_73_price_structure_integration.py tests/test_66_decision_logger.py tests/test_68_price_structure.py -v
```

---

## Referências

- `engine/orchestrator.py` — isolamento try/except (linhas ~310-350)
- `engine/signals/price_structure.py` — `price_structure_to_json` (linhas finais)
- `engine/agents/confidence.py` — conversão em `compute_confidence`
- `tests/test_86_structure_shadow_safety.py` — testes de segurança
- `tests/test_73_price_structure_integration.py` — integração causalidade
