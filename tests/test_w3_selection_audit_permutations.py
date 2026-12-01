"""Teste de invariantes de auditoria de seleção wave3 — permutations de candidatos.

Verifica que audit_selection comporta-se corretamente independentemente da ordem
dos candidatos: maior aprovado vence; empate preserva primeira ocorrência na
ordem de candidates; reason correto; digest igual a select_instrument;
inputs preservados.
"""
import itertools
import hashlib
import json
import pytest

from engine.data.w3_selection_audit import audit_selection
from engine.data.w3_selector import SelectionError, select_instrument, APPROVED_SYMBOLS


def _digest_of(symbol: str) -> str:
    """Replica o digest estável do seletor."""
    canonical = json.dumps({"symbol": symbol}, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


# Escolhe 3 aprovados + 1 inválido do universo real
_approved = sorted(APPROVED_SYMBOLS)
CANDIDATOS_BASE = [_approved[0], _approved[1], _approved[2], "INVALID_X"]

# Scores FIXOS por símbolo (fora do loop de permutations)
# Cenário 1: highest único -> _approved[0] vence com 0.9
# Cenário 2: empate top 2 -> _approved[0] e _approved[1] empatados em 0.9
FIXED_SCORES_HIGHEST = {
    _approved[0]: 0.9,
    _approved[1]: 0.8,
    _approved[2]: 0.7,
    "INVALID_X": 0.5,
}
FIXED_SCORES_TIE = {
    _approved[0]: 0.9,
    _approved[1]: 0.9,  # empate com _approved[0]
    _approved[2]: 0.7,
    "INVALID_X": 0.5,
}


def _make_permutation_tests():
    """Gera testes parametrizados para todas as permutações."""
    test_cases = []
    
    for perm in itertools.permutations(CANDIDATOS_BASE):
        candidates = list(perm)
        
        # Cenário 1: score maior único (scores fixos por símbolo)
        # _approved[0] tem 0.9 (maior único), vence independentemente da posição
        test_cases.append((
            f"highest_{'_'.join(candidates)}",
            candidates,
            FIXED_SCORES_HIGHEST,
            _approved[0],
            0.9,
            "highest_score",
        ))
        
        # Cenário 2: empate entre 2 aprovados fixos (_approved[0] e _approved[1] em 0.9)
        # Vence o primeiro dos dois empatados na ordem de candidates
        tied_symbols = {_approved[0], _approved[1]}
        expected_tie = next(c for c in candidates if c in tied_symbols)
        
        test_cases.append((
            f"tie_{'_'.join(candidates)}",
            candidates,
            FIXED_SCORES_TIE,
            expected_tie,
            0.9,
            "tied_highest_score_original_order",
        ))
    
    return test_cases


@pytest.mark.parametrize(
    "name,candidates,scores,expected_symbol,expected_score,expected_reason",
    _make_permutation_tests(),
    ids=lambda x: x[0] if isinstance(x, tuple) else str(x)
)
def test_audit_selection_permutations_invariants(
    name, candidates, scores, expected_symbol, expected_score, expected_reason
):
    """Testa invariantes de audit_selection em todas as permutações de candidatos.
    
    Para cada permutação de 3 aprovados + 1 inválido:
    - maior score único: seleciona o aprovado com maior score fixo
    - empate 2 top fixos: seleciona o primeiro empatado na ordem de candidates
    - reason correto
    - digest igual a select_instrument
    - inputs preservados
    """
    # Copia inputs para verificar imutabilidade
    candidates_copy = list(candidates)
    scores_copy = dict(scores) if scores is not None else None

    result = audit_selection(candidates, scores)

    # Validar chaves exatas do dict de resultado
    assert set(result.keys()) == {"symbol", "selected_score", "reason", "selection_digest"}

    # Validar dict exato
    assert result["symbol"] == expected_symbol, f"symbol: got {result['symbol']}, expected {expected_symbol}"
    assert result["selected_score"] == expected_score, f"score: got {result['selected_score']}, expected {expected_score}"
    assert result["reason"] == expected_reason, f"reason: got {result['reason']}, expected {expected_reason}"
    assert result["selection_digest"] == _digest_of(expected_symbol), f"digest mismatch"

    # selection_digest deve ser igual ao de select_instrument
    direct = select_instrument(candidates, scores)
    assert result["selection_digest"] == direct["instrument_scope"]["selection_digest"], "digest differs from select_instrument"

    # Inputs não mudam
    assert candidates == candidates_copy, "candidates list mutated"
    if scores is not None:
        assert scores == scores_copy, "scores dict mutated"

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
