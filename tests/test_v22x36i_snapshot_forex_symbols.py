"""v22x36i: snapshot da reserva aceita o universo frx25 (forex_symbols)."""
import sqlite3
from contextlib import contextmanager
from decimal import Decimal

import pytest

import engine.application.forex_demo_dispatch_ledger as led

NOW = 1_800_000_000_000
ROW = (1, 1, 'frxAUDCHF', 1_800_000_000, 'CALL', 1.9, 900, 1, 1.0)


def _monta(monkeypatch):
    con = sqlite3.connect(':memory:', isolation_level=None)
    con.execute('CREATE TABLE signals(id INTEGER, symbol TEXT, epoch INTEGER)')
    con.execute('CREATE TABLE decisions(id INTEGER, signal_id INTEGER,'
                ' direction TEXT, payout REAL, duration_s INTEGER,'
                ' approved INTEGER, stake REAL)')
    con.execute("INSERT INTO signals VALUES(1,'frxAUDCHF',1800000000)")
    con.execute("INSERT INTO decisions VALUES(1,1,'CALL',1.9,900,1,1.0)")

    @contextmanager
    def tx(conn):
        yield

    monkeypatch.setattr(led, '_time', lambda *a, **k: None)
    monkeypatch.setattr(led, '_durable', lambda c: None)
    monkeypatch.setattr(led, '_tx', tx)
    monkeypatch.setattr(led, '_context', lambda c, x: {'frxAUDCHF': 'sc'})
    monkeypatch.setattr(
        led, '_row',
        lambda c, k: ('sc', 1, 'p1', 1, NOW - 10, 'intent', None, None))
    return con


def test_par_frx25_sem_forex_symbols_continua_recusado(monkeypatch):
    con = _monta(monkeypatch)
    with pytest.raises(ValueError, match='decision_binding_changed'):
        led.snapshot_reserved_demo_intent(
            con, context=None, symbol='frxAUDCHF', decision_row=ROW,
            proposal_id='p1', now_ms=NOW, stake_usd=Decimal('1'))


def test_par_frx25_com_forex_symbols_e_aceito(monkeypatch):
    con = _monta(monkeypatch)
    b = led.snapshot_reserved_demo_intent(
        con, context=None, symbol='frxAUDCHF', decision_row=ROW,
        proposal_id='p1', now_ms=NOW,
        stake_usd=Decimal('1'),
        forex_symbols=frozenset({'frxAUDCHF'}))
    assert b.symbol == 'frxAUDCHF' and b.proposal_id == 'p1'
