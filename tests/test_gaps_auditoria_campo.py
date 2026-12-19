"""Gaps de campo: regime real no journal (item 17), snapshot de
ativos/empilhar e motivos da sombra (item 14) no registro."""
import sqlite3

from engine.data.auditoria_decisao import monta_auditoria_decisao
from scripts.aceite_1_live_demo import _persist_decision


def _conn():
    conn = sqlite3.connect(':memory:', isolation_level=None)
    conn.executescript(
        'CREATE TABLE signals(id INTEGER PRIMARY KEY, symbol TEXT,'
        ' epoch INTEGER, regime TEXT, indicators TEXT, conta TEXT);'
        'CREATE TABLE decisions(id INTEGER PRIMARY KEY, signal_id INTEGER,'
        ' direction TEXT, payout REAL, duration_s INTEGER, approved INTEGER,'
        ' stake REAL, reasons TEXT, conta TEXT);')
    return conn


def test_item17_regime_real_gravado_no_signal():
    conn = _conn()
    sid, _ = _persist_decision(
        conn, symbol='frxEURUSD', direction='CALL', payout=1.9,
        epoch=1000, now_ms=1000000, stake_usd=__import__('decimal').Decimal('1.00'), regime='sideways')
    assert conn.execute(
        'SELECT regime FROM signals WHERE id=?', (sid,)).fetchone()[0] \
        == 'sideways'


def test_item17_regime_invalido_mantem_legado():
    conn = _conn()
    sid, _ = _persist_decision(
        conn, symbol='frxEURUSD', direction='CALL', payout=1.9,
        epoch=1000, now_ms=1000000, stake_usd=__import__('decimal').Decimal('1.00'), regime='live')
    assert conn.execute(
        'SELECT regime FROM signals WHERE id=?', (sid,)).fetchone()[0] \
        == 'live'


def test_empilhar_snapshot_ativos_na_auditoria():
    payload = monta_auditoria_decisao(
        symbol='frxEURUSD', direction='CALL',
        ativos=[{'symbol': 'frxEURUSD', 'direction': 'CALL'},
                {'symbol': 'frxGBPUSD', 'direction': 'PUT'},
                {'symbol': 'frxUSDJPY', 'direction': None}])
    assert payload['empilhou_mesma_direcao'] is True
    assert payload['ativos_abertos'] == [
        {'symbol': 'frxEURUSD', 'direction': 'CALL'},
        {'symbol': 'frxGBPUSD', 'direction': 'PUT'}]
    payload2 = monta_auditoria_decisao(
        symbol='frxEURUSD', direction='PUT',
        ativos=[{'symbol': 'frxEURUSD', 'direction': 'CALL'}])
    assert payload2['empilhou_mesma_direcao'] is False
