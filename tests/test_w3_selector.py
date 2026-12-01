"""Teste básico do seletor wave3 (multi-ativo)."""
import hashlib
import json
import math

import pytest

from engine.data.w3_selector import (
    SelectionError,
    Wave3Selector,
    select_instrument,
)


def test_selecao_com_entrada_minima_valida_retorna_ativo_esperado():
    """Seleção com entrada mínima válida retorna o ativo esperado com instrument_scope e selection_digest."""
    candidates = ["frxEURUSD", "frxGBPUSD"]
    result = select_instrument(candidates)
    
    # Deve retornar o primeiro ativo válido
    assert result["symbol"] == "frxEURUSD"
    
    # Deve incluir instrument_scope
    assert "instrument_scope" in result
    assert result["instrument_scope"]["symbol"] == "frxEURUSD"
    assert "selection_digest" in result["instrument_scope"]
    
    # selection_digest deve ser SHA256 estável
    digest = result["instrument_scope"]["selection_digest"]
    assert len(digest) == 64
    assert all(c in "0123456789abcdef" for c in digest)
    
    # Digest deve ser determinístico para a mesma entrada
    result2 = select_instrument(candidates)
    assert result2["instrument_scope"]["selection_digest"] == digest


def test_selecao_com_lista_vazia_levanta_erro():
    """Lista vazia de candidatos levanta SelectionError."""
    with pytest.raises(SelectionError) as exc:
        select_instrument([])
    assert exc.value.reason == "no_candidates"


def test_selecao_com_simbolo_invalido_levanta_erro():
    """Símbolo não aprovado levanta SelectionError."""
    with pytest.raises(SelectionError) as exc:
        select_instrument(["INVALID_SYMBOL"])
    assert exc.value.reason == "symbol_not_approved"


@pytest.mark.parametrize("name,candidates,scores,expected_symbol,expected_reason", [
    # maiorvence: maior score vence entre aprovados
    ("maiorvence",
     ["frxEURUSD", "frxGBPUSD", "frxUSDJPY"],
     {"frxEURUSD": 0.5, "frxGBPUSD": 0.9, "frxUSDJPY": 0.3},
     "frxGBPUSD",
     None),

    # empateordemoriginal: empate preserva ordem original em candidates
    ("empateordemoriginal",
     ["frxEURUSD", "frxGBPUSD", "frxUSDJPY"],
     {"frxEURUSD": 0.7, "frxGBPUSD": 0.7, "frxUSDJPY": 0.3},
     "frxEURUSD",
     None),

    # invalidoaltoforauniversonaovence: score alto em símbolo não aprovado não conta
    ("invalidoaltoforauniversonaovence",
     ["frxEURUSD", "INVALID_HIGH", "frxGBPUSD"],
     {"frxEURUSD": 0.4, "INVALID_HIGH": 0.99, "frxGBPUSD": 0.6},
     "frxGBPUSD",
     None),

    # scorefaltante: score faltante para aprovado levanta invalid_scores
    ("scorefaltante",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": 0.5},
     None,
     "invalid_scores"),

    # NaN: score NaN para aprovado levanta invalid_scores
    ("NaN",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": float('nan'), "frxGBPUSD": 0.6},
     None,
     "invalid_scores"),

    # inf: score +inf para aprovado levanta invalid_scores
    ("inf",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": float('inf'), "frxGBPUSD": 0.6},
     None,
     "invalid_scores"),

    # -inf: score -inf para aprovado levanta invalid_scores
    ("neg_inf",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": float('-inf'), "frxGBPUSD": 0.6},
     None,
     "invalid_scores"),

    # bool: score bool para aprovado levanta invalid_scores
    ("bool",
     ["frxEURUSD", "frxGBPUSD"],
     {"frxEURUSD": True, "frxGBPUSD": 0.6},
     None,
     "invalid_scores"),

    # semscorescomportamentoantigo: sem scores, primeiro aprovado vence (comportamento antigo)
    ("semscorescomportamentoantigo",
     ["INVALID_A", "frxGBPUSD", "frxEURUSD"],
     None,
     "frxGBPUSD",
     None),
], ids=lambda x: x if isinstance(x, str) else str(x))
def test_scores_contract(name, candidates, scores, expected_symbol, expected_reason):
    """Testa contrato de scores do select_instrument / Wave3Selector."""
    from engine.data.w3_selector import SelectionError, select_instrument, Wave3Selector

    if expected_reason is not None:
        with pytest.raises(SelectionError) as exc:
            select_instrument(candidates, scores)
        assert exc.value.reason == expected_reason
    else:
        result = select_instrument(candidates, scores)
        assert result["symbol"] == expected_symbol
        assert result["instrument_scope"]["symbol"] == expected_symbol


def test_selecao_com_lista_mista_retorna_primeiro_aprovado():
    """Lista com candidatos invalidos e validos retorna o primeiro aprovado, ignorando os invalidos."""
    from engine.data.w3_selector import select_instrument
    result = select_instrument(["INVALID_A", "INVALID_B", "frxGBPUSD", "frxEURUSD"])
    assert result["symbol"] == "frxGBPUSD"
    assert result["instrument_scope"]["symbol"] == "frxGBPUSD"


def test_seletor_com_universo_customizado_respeita_aprovados():
    """Wave3Selector com conjunto customizado de aprovados seleciona dentro dele e rejeita fora dele."""
    import pytest
    from engine.data.w3_selector import SelectionError, Wave3Selector
    selector = Wave3Selector(approved_symbols=frozenset({"frxUSDMXN", "frxUSDPLN"}))
    result = selector.select(["frxEURUSD", "frxUSDMXN"])
    assert result["symbol"] == "frxUSDMXN"
    with pytest.raises(SelectionError) as exc:
        selector.select(["frxEURUSD"])
    assert exc.value.reason == "symbol_not_approved"

# Todos reprovados: sem scores e com scores finitos -> symbol_not_approved
@pytest.mark.parametrize("candidates,scores", [
    # sem scores
    (["INVALID_A", "INVALID_B"], None),
    (["NOT_APPROVED_1", "NOT_APPROVED_2"], None),
    # com scores finitos
    (["INVALID_A", "INVALID_B"], {"INVALID_A": 0.5, "INVALID_B": 0.9}),
    (["NOT_APPROVED_1", "NOT_APPROVED_2"], {"NOT_APPROVED_1": 1.0, "NOT_APPROVED_2": -0.5}),
    (["BAD_SYMBOL"], {"BAD_SYMBOL": 0.0}),
], ids=[
    "sem_scores_dois_invalidos",
    "sem_scores_dois_outros_invalidos",
    "com_scores_finitos_dois_invalidos",
    "com_scores_finitos_negativo_e_positivo",
    "com_scores_finito_unico_invalido",
])
def test_todos_reprovados_sem_scores_e_com_scores_finitos_levanta_symbol_not_approved(candidates, scores):
    """Todos candidatos reprovados (sem scores ou com scores finitos) levantam SelectionError reason symbol_not_approved."""
    with pytest.raises(SelectionError) as exc:
        select_instrument(candidates, scores)
    assert exc.value.reason == "symbol_not_approved"
