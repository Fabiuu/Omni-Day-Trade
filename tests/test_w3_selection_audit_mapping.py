"""Testes de auditoria wave3 — mappings readonly e ordem estável de candidatos."""
import hashlib
import json
from types import MappingProxyType

import pytest

from engine.data.w3_selection_audit import audit_selection
from engine.data.w3_selector import SelectionError, select_instrument


def _digest_of(symbol: str) -> str:
    """Replica o digest estável do seletor."""
    canonical = json.dumps({"symbol": symbol}, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


@pytest.mark.parametrize("name,candidates,scores,expected_symbol,expected_score,expected_reason", [
    # readonlyMappingProxyType: scores readonly aceitos sem mutação
    ("readonlyMappingProxyType",
     ["frxEURUSD", "frxGBPUSD", "frxUSDJPY"],
     MappingProxyType({"frxEURUSD": 0.5, "frxGBPUSD": 0.9, "frxUSDJPY": 0.3}),
     "frxGBPUSD", 0.9, "highest_score"),

    # dictscoresordemreversa: dict com ordem reversa não afeta escolha
    ("dictscoresordemreversa",
     ["frxEURUSD", "frxGBPUSD", "frxUSDJPY"],
     {"frxUSDJPY": 0.3, "frxGBPUSD": 0.9, "frxEURUSD": 0.5},
     "frxGBPUSD", 0.9, "highest_score"),

    # empatecominvalidafrente: empate com inválido à frente preserva ordem aprovados
    ("empatecominvalidafrente",
     ["INVALID_X", "frxEURUSD", "frxGBPUSD", "frxUSDJPY"],
     {"frxEURUSD": 0.7, "frxGBPUSD": 0.7, "frxUSDJPY": 0.3, "INVALID_X": 0.99},
     "frxEURUSD", 0.7, "tied_highest_score_original_order"),
], ids=lambda x: x if isinstance(x, str) else str(x))
def test_audit_selection_mapping_e_ordem(name, candidates, scores, expected_symbol, expected_score, expected_reason):
    """Testa auditoria com mappings readonly, ordem reversa e empate com inválido."""
    # Copia inputs para verificar imutabilidade
    candidates_copy = list(candidates)
    # Para MappingProxyType, criar cópia do dict subjacente
    if isinstance(scores, MappingProxyType):
        scores_copy = dict(scores)
    elif scores is not None:
        scores_copy = dict(scores)
    else:
        scores_copy = None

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
    assert result["symbol"] == direct["symbol"]

    # Inputs não mudam
    assert candidates == candidates_copy
    if scores is not None:
        if isinstance(scores, MappingProxyType):
            # Verificar que o dict subjacente não mudou
            assert dict(scores) == scores_copy
        else:
            assert scores == scores_copy


@pytest.mark.parametrize("name,candidates,scores,expected_reason", [
    # readonlyvazio: MappingProxyType vazio com aprovados -> symbol_not_approved
    ("readonlyvazio",
     ["frxEURUSD", "frxGBPUSD"],
     MappingProxyType({}),
     "invalid_scores"),

    # readonlyfaltante: MappingProxyType sem score para aprovado
    ("readonlyfaltante",
     ["frxEURUSD", "frxGBPUSD"],
     MappingProxyType({"frxEURUSD": 0.5}),
     "invalid_scores"),

    # readonlyNaN: MappingProxyType com NaN
    ("readonlyNaN",
     ["frxEURUSD", "frxGBPUSD"],
     MappingProxyType({"frxEURUSD": float('nan'), "frxGBPUSD": 0.6}),
     "invalid_scores"),
], ids=lambda x: x if isinstance(x, str) else str(x))
def test_audit_selection_mapping_erro(name, candidates, scores, expected_reason):
    """Testa auditoria propagando SelectionError com mappings readonly."""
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
        assert dict(scores) == scores_copy
