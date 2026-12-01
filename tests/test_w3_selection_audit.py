"""Teste de auditoria de seleção wave3 — audit_selection."""
import hashlib
import json

import pytest

from engine.data.w3_selection_audit import audit_selection
from engine.data.w3_selector import SelectionError, select_instrument


def _digest_of(symbol: str) -> str:
    """Replica o digest estável do seletor."""
    canonical = json.dumps({"symbol": symbol}, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


@pytest.mark.parametrize("name,candidates,scores,expected_symbol,expected_score,expected_reason", [
    # maior: maior score vence entre aprovados
    ("maior",
     ["frxEURUSD", "frxGBPUSD", "frxUSDJPY"],
     {"frxEURUSD": 0.5, "frxGBPUSD": 0.9, "frxUSDJPY": 0.3},
     "frxGBPUSD", 0.9, "highest_score"),

    # empateordem: empate preserva ordem original em candidates
    ("empateordem",
     ["frxEURUSD", "frxGBPUSD", "frxUSDJPY"],
     {"frxEURUSD": 0.7, "frxGBPUSD": 0.7, "frxUSDJPY": 0.3},
     "frxEURUSD", 0.7, "tied_highest_score_original_order"),

    # semscores: sem scores, primeiro aprovado vence
    ("semscores",
     ["INVALID_A", "frxGBPUSD", "frxEURUSD"],
     None,
     "frxGBPUSD", None, "first_approved_without_scores"),

    # negativos: score mais alto (menos negativo) vence
    ("negativos",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": -0.9, "frxGBPUSD": -0.2},
     "frxGBPUSD", -0.2, "highest_score"),

    # empatenegativos: empate preserva ordem original
    ("empatenegativos",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": -0.2, "frxGBPUSD": -0.2},
     "frxEURUSD", -0.2, "tied_highest_score_original_order"),

    # duplicatamesmosimbolonaoempate: duplicata do mesmo símbolo não conta como empate
    ("duplicatamesmosimbolonaoempate",
     ["frxEURUSD", "frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": 0.8, "frxGBPUSD": 0.6},
     "frxEURUSD", 0.8, "highest_score"),

    # simboloreprovadoscorealtonaovence: símbolo reprovado com score alto não vence
    ("simboloreprovadoscorealtonaovence",
     ["frxEURUSD", "INVALID_HIGH", "frxGBPUSD"],
     {"frxEURUSD": 0.4, "INVALID_HIGH": 0.99, "frxGBPUSD": 0.6},
     "frxGBPUSD", 0.6, "highest_score"),
], ids=lambda x: x if isinstance(x, str) else str(x))
def test_audit_selection_sucesso(name, candidates, scores, expected_symbol, expected_score, expected_reason):
    """Testa auditoria de seleção com sucesso."""
    # Copia inputs para verificar imutabilidade
    candidates_copy = list(candidates)
    scores_copy = dict(scores) if scores is not None else None

    result = audit_selection(candidates, scores)

    # Validar chaves exatas do dict de resultado
    assert set(result.keys()) == {"symbol", "selected_score", "reason", "selection_digest"}

    # Validar dict exato
    assert result["symbol"] == expected_symbol
    assert result["selected_score"] == expected_score
    assert result["reason"] == expected_reason
    assert result["selection_digest"] == _digest_of(expected_symbol)

    # selection_digest deve ser igual ao de select_instrument
    direct = select_instrument(candidates, scores)
    assert result["selection_digest"] == direct["instrument_scope"]["selection_digest"]

    # Inputs não mudam
    assert candidates == candidates_copy
    if scores is not None:
        assert scores == scores_copy

    # Roundtrip JSON: json.dumps(record, sort_keys=True, allow_nan=False) numa linha
    record = {
        "symbol": result["symbol"],
        "selected_score": result["selected_score"],
        "reason": result["reason"],
        "selection_digest": result["selection_digest"],
    }
    dumped = json.dumps(record, sort_keys=True, allow_nan=False)
    # JSON deve ser single-line (sem \n)
    assert "\n" not in dumped
    # Dict exato com 4 campos
    assert set(record.keys()) == {"symbol", "selected_score", "reason", "selection_digest"}
    loaded = json.loads(dumped)
    assert loaded == record


@pytest.mark.parametrize("name,candidates,scores,expected_reason", [
    # todosreprovados: todos candidatos reprovados
    ("todosreprovados",
     ["INVALID_A", "INVALID_B"],
     {"INVALID_A": 0.5, "INVALID_B": 0.9},
     "symbol_not_approved"),

    # empty: lista vazia
    ("empty",
     [],
     None,
     "no_candidates"),

    # missing: score faltante para aprovado
    ("missing",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": 0.5},
     "invalid_scores"),

    # NaN: score NaN para aprovado
    ("NaN",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": float('nan'), "frxGBPUSD": 0.6},
     "invalid_scores"),

    # inf: score +inf para aprovado
    ("inf",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": float('inf'), "frxGBPUSD": 0.6},
     "invalid_scores"),

    # -inf: score -inf para aprovado
    ("neg_inf",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": float('-inf'), "frxGBPUSD": 0.6},
     "invalid_scores"),

    # bool: score bool para aprovado
    ("bool",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": True, "frxGBPUSD": 0.6},
     "invalid_scores"),

    # todosreprovados_semscores: sem scores e todos reprovados
    ("todosreprovados_semscores",
     ["NOT_APPROVED_1", "NOT_APPROVED_2"],
     None,
     "symbol_not_approved"),
], ids=lambda x: x if isinstance(x, str) else str(x))
def test_audit_selection_erro(name, candidates, scores, expected_reason):
    """Testa auditoria de seleção propagando SelectionError com reason correto."""
    # Copia inputs para verificar imutabilidade
    candidates_copy = list(candidates)
    scores_copy = dict(scores) if scores is not None else None

    with pytest.raises(SelectionError) as exc:
        audit_selection(candidates, scores)

    # Validar reason
    assert exc.value.reason == expected_reason

    # Inputs não mudam
    assert candidates == candidates_copy
    if scores is not None:
        assert scores == scores_copy
