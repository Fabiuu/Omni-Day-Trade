"""Tarefa 140: reconciliador de decisões paper pelo preço (sem Deriv, sem ordem)."""
import pytest

from engine.agents.paper_reconciler import (
    PaperPosition, reconcile, reconcile_many,
)


def _ticks(table):
    """Fonte fake: {symbol: [(ts, preço), ...]} -> callable spot_at."""
    def spot_at(symbol, earliest, latest):
        for ts, price in sorted(table.get(symbol, [])):
            if earliest <= ts <= latest:
                return ts, price
        return None
    return spot_at


def _pos(direction="CALL", entry_spot=100.0, entry_ts=1_000, duration=60, pid="p1"):
    return PaperPosition(position_id=pid, symbol="R_100", direction=direction,
                         entry_ts=entry_ts, entry_spot=entry_spot,
                         duration_s=duration)


def test_call_wins_when_price_rises():
    spot = _ticks({"R_100": [(1_060, 100.5)]})
    out = reconcile(_pos("CALL"), spot)
    assert out.outcome == "win" and out.exit_ts == 1_060 and out.exit_spot == 100.5


def test_call_loses_when_price_falls():
    spot = _ticks({"R_100": [(1_060, 99.9)]})
    assert reconcile(_pos("CALL"), spot).outcome == "loss"


def test_put_wins_when_price_falls():
    spot = _ticks({"R_100": [(1_060, 99.9)]})
    assert reconcile(_pos("PUT"), spot).outcome == "win"


def test_exact_tie_is_void():
    spot = _ticks({"R_100": [(1_060, 100.0)]})
    out = reconcile(_pos("CALL"), spot)
    assert out.outcome == "void" and "empate" in out.reason


def test_no_price_yet_returns_none_pending():
    spot = _ticks({"R_100": [(9_999, 101.0)]})  # só tick muito depois da janela
    assert reconcile(_pos(), spot) is None


def test_tolerance_window_picks_first_tick_inside():
    spot = _ticks({"R_100": [(1_062, 101.0), (1_064, 99.0)]})
    out = reconcile(_pos("CALL"), spot, tolerance_s=5)
    assert out.exit_ts == 1_062  # primeiro tick dentro da janela [1060, 1065]


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        reconcile(_pos(direction="UP"), _ticks({}))
    with pytest.raises(ValueError):
        reconcile(_pos(duration=0), _ticks({}))


def test_reconcile_many_splits_outcomes_and_pending():
    spot = _ticks({"R_100": [(1_060, 100.5)]})
    positions = [_pos(pid="resolvida"), _pos(pid="pendente", entry_ts=5_000)]
    outcomes, pending = reconcile_many(positions, spot)
    assert [o.position_id for o in outcomes] == ["resolvida"]
    assert [p.position_id for p in pending] == ["pendente"]


def test_symbols_do_not_cross():
    # preço só existe em outro ativo: posição segue pendente
    spot = _ticks({"R_75": [(1_060, 200.0)]})
    assert reconcile(_pos(), spot) is None


def test_outcome_is_marked_proxy_not_calibrated():
    spot = _ticks({"R_100": [(1_060, 100.5)]})
    out = reconcile(_pos(), spot)
    assert out.proxy is True and out.calibrated is False


def test_latency_is_labeled_exactly():
    spot = _ticks({"R_100": [(1_063, 100.5)]})  # 3s após o vencimento
    out = reconcile(_pos(), spot)
    assert out.latency_s == 3


def test_validations_finite_time_quantity_symbol():
    import math
    with pytest.raises(ValueError):
        reconcile(_pos(entry_spot=math.nan), _ticks({}))       # preço não finito
    with pytest.raises(ValueError):
        reconcile(_pos(entry_spot=-1.0), _ticks({}))           # quantidade inválida
    with pytest.raises(ValueError):
        reconcile(_pos(entry_ts=-5), _ticks({}))               # tempo inválido
    bad = PaperPosition(position_id="p", symbol="", direction="CALL",
                        entry_ts=1_000, entry_spot=100.0, duration_s=60)
    with pytest.raises(ValueError):
        reconcile(bad, _ticks({}))                             # ativo vazio
    with pytest.raises(ValueError):
        spot = _ticks({"R_100": [(1_060, math.inf)]})
        reconcile(_pos(), spot)                                # saída não finita
