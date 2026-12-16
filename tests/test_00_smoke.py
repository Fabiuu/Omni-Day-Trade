"""Testes que já passam hoje: provam que o esqueleto e o ambiente estão sãos."""
from engine.config import get_settings
from engine.models import Direction, Tick
from engine.signals.filters import break_even_win_rate
from engine.storage import db


def test_config_defaults():
    s = get_settings()
    assert s.deriv_app_id == 1089
    assert s.symbols == ["frxEURUSD"]


def test_models_e_schema(tmp_path):
    conn = db.connect(str(tmp_path / "t.db"))
    db.insert_ticks(conn, [Tick(symbol="R_100", epoch=1, quote=100.0, pip_size=0.001, received_ms=1)])
    assert db.count_rows(conn, "ticks") == 1
    db.log_journal(conn, "teste", {"ok": True})
    assert db.count_rows(conn, "journal") == 1


def test_break_even():
    assert abs(break_even_win_rate(1.90) - 0.5263) < 0.001  # payout TOTAL
    assert Direction.CALL.value == "CALL"
