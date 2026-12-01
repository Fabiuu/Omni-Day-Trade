"""Testes do medidor de confianca (T72). Offline, deterministico."""
import pytest

from engine.agents.confidence import (
    MIN_ELIGIBLE_VOTES_FOR_CALIBRATION as MIN_N,
    compute_confidence,
)
from engine.data.market_domain import MarketDomain
from engine.models import Regime, Vote

REGIME = list(Regime)[0]


def _v(name, approve=True, conf=0.8):
    return Vote(agent_name=name, approve=approve, confidence=conf, rationale="")


def _calc(votes, stats, cuts=None, **kw):
    return compute_confidence(votes, stats, REGIME, MarketDomain.BINARY, cuts or [], **kw)


def test_no_history_scores_zero_and_not_calibrated():
    r = _calc([_v("a"), _v("b")], {})
    assert r.score == 0 and r.calibrated is False
    assert all("sem histórico" in k for k in r.componentes)
    assert any("não calibrado" in x for x in r.razoes)


def test_history_gives_score_and_calibrated():
    r = _calc([_v("a", conf=0.8)], {"a": (MIN_N, 24, 0.8)})
    assert r.calibrated is True
    assert r.score == 80


def test_score_always_in_range():
    for conf in (0.0, 0.5, 1.0):
        for appr in (True, False):
            r = _calc([_v("a", appr, conf)], {"a": (MIN_N * 2, 50, 0.9)})
            assert 0 <= r.score <= 100


def test_cut_zeroes_score_with_reason():
    r = _calc([_v("a")], {"a": (MIN_N, 30, 1.0)}, cuts=[{"stage": "risco", "reason": "limite_diario"}])
    assert r.score == 0
    assert "limite_diario" in r.razoes[0]


def test_no_votes_zero():
    assert _calc([], {}).score == 0


def test_agent_without_history_does_not_raise_score():
    base = _calc([_v("a", conf=0.6)], {"a": (MIN_N, 20, 0.6)})
    more = _calc([_v("a", conf=0.6), _v("novo", True, 1.0)], {"a": (MIN_N, 20, 0.6)})
    assert more.score <= base.score


def test_more_weighted_agreement_does_not_reduce_score():
    stats = {"a": (MIN_N, 20, 0.7), "b": (MIN_N, 20, 0.7)}
    split = _calc([_v("a", True, 0.8), _v("b", False, 0.8)], stats)
    agree = _calc([_v("a", True, 0.8), _v("b", True, 0.8)], stats)
    assert agree.score >= split.score


def test_weight_comes_only_from_measured_accuracy():
    good = _calc([_v("a", True, 0.5), _v("b", False, 0.9)], {"a": (MIN_N, 28, 0.93), "b": (MIN_N, 10, 0.33)})
    bad = _calc([_v("a", True, 0.5), _v("b", False, 0.9)], {"a": (MIN_N, 10, 0.33), "b": (MIN_N, 28, 0.93)})
    assert good.score > bad.score


def test_cross_domain_symbol_rejected():
    allowed = frozenset({"R_100", "R_50"})
    with pytest.raises(ValueError):
        _calc([_v("a")], {}, symbol="XYZ1", allowed_symbols=allowed)
    assert _calc([_v("a")], {}, symbol="R_100", allowed_symbols=allowed).domain == "binary"


def test_deterministic():
    stats = {"a": (MIN_N, 20, 0.7)}
    assert _calc([_v("a")], stats) == _calc([_v("a")], stats)
