"""Tarefa 139: replay temporal do scorecard (sem lookahead por construção)."""
import pytest

from engine.agents.evidence_scorecard import ScoredDecision
from engine.agents.memory_replay import multiplier_series, replay_cuts


KEY = dict(agent="favor", symbol="R_100", direction="CALL", duration_s=120,
           broker="deriv", product="options_rise_fall",
           environment="paper", provenance="paper_price_proxy")


def _dec(resolved, outcome="win", agent="favor", generated=None):
    return ScoredDecision(
        agent=agent, symbol="R_100", direction="CALL", duration_s=120,
        broker="deriv", product="options_rise_fall",
        environment="paper", provenance="paper_price_proxy",
        approve=True, outcome=outcome, payout=1.9, decided_ts=resolved - 300,
        resolved_ts=resolved,
        generated_ts=resolved if generated is None else generated,
    )


def test_replay_empty():
    assert replay_cuts([]) == []


def test_replay_requires_step_or_cuts():
    with pytest.raises(ValueError):
        replay_cuts([_dec(1000)])


def test_step_generates_cuts_covering_range():
    decisions = [_dec(1_000), _dec(2_500)]
    snaps = replay_cuts(decisions, step_s=1_000)
    assert [s.as_of_ts for s in snaps] == [1_000, 2_000, 2_500]


def test_no_lookahead_by_construction():
    # decisão com resultado em t=5000 não pode aparecer em cortes anteriores
    decisions = [_dec(1_000), _dec(5_000)]
    snaps = replay_cuts(decisions, cuts=[2_000, 6_000])
    assert sum(s.scores[0].n for s in snaps if s.scores) == 1 + 2
    early = snaps[0].scores[0]
    assert early.n == 1  # só a primeira decisão existia no corte


def test_backfill_tardio_nao_vaza():
    # resultado antigo (t=500) mas registro gerado em t=9000: antes de 9000, nada
    decisions = [_dec(500, generated=9_000)]
    snaps = replay_cuts(decisions, cuts=[1_000, 10_000])
    assert snaps[0].scores == ()
    assert snaps[1].scores[0].n == 1


def test_multiplier_series_evolves_and_defaults_to_one():
    # 20 losses + 5 wins: variância > 0, média negativa -> t-stat bem negativo
    outcomes = ["loss"] * 20 + ["win"] * 5
    decisions = [_dec(1_000 + i * 1_000, outcome=o) for i, o in enumerate(outcomes)]
    snaps = replay_cuts(decisions, cuts=[5_000, 25_000])
    series = multiplier_series(snaps, **KEY)
    assert series[0] == (5_000, 1.0)   # 5 evidências: abaixo do mínimo de 20
    assert series[1][1] == 0.25        # t-stat negativo forte: piso do multiplicador
