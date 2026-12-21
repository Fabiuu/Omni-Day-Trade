"""Frente 4+7: issues 8, 35, 372, 432 (codigo que faltava)."""
import json
import sqlite3
import time

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112


def test_issue8_sombra_alinhada_25():
    # Item 3: sombra/host DEMO legado removidos; o alinhamento de 25
    # pares que resta vivo e o feed publico contra o universo.
    from engine.data.forex_public_feed import PAIRS as FEED_PAIRS
    assert set(FEED_PAIRS) == set(FOREX_UNIVERSE_20261112)
    assert len(FEED_PAIRS) == 25



def test_issue432_journal_mono_crescente(tmp_path):
    from engine.storage.db import connect, log_journal
    conn = connect(str(tmp_path / 'j.db'))
    log_journal(conn, 'recibo', {'n': 1})
    log_journal(conn, 'stop', {'n': 2})
    rows = [json.loads(r[0]) for r in conn.execute(
        "SELECT payload FROM journal ORDER BY id")]
    assert rows[0]['_mono_ns'] <= rows[1]['_mono_ns']
    assert rows[0]['n'] == 1
    conn.close()


def test_issue35_retencao_ticks_relatorio_e_apaga(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'run_backup_daily', 'scripts/run_backup_daily.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    db = tmp_path / 'w.db'
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE ticks (symbol TEXT, epoch INTEGER, "
                 "quote REAL, pip_size REAL, received_ms INTEGER)")
    velho = int(time.time()) - 30 * 86400
    conn.execute("INSERT INTO ticks VALUES ('frxEURUSD', ?, 1.0, 0.0001, 0)",
                 (velho,))
    conn.commit(); conn.close()
    out = mod.retencao_ticks([str(db)], env={})
    assert out == [{'db': str(db), 'ticks': 1, 'dry_run': True}]
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM ticks").fetchone()[0] == 1
    conn.close()
    out = mod.retencao_ticks([str(db)], env={'ODT_RETENCAO_APAGA': '1'})
    assert out[0]['dry_run'] is False and out[0]['ticks'] == 1
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM ticks").fetchone()[0] == 0
    conn.close()


def test_issue372_evento_grava_sombra_e_exigida():
    src = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    i = src.index("gate_reason='payout_conf_ausente'")
    trecho = src[max(0, i-400):]
    trecho = trecho[:trecho.index('\n\n')]
    assert 'sombra_vetaria=True' in trecho
    assert 'confianca_exigida=_exig372' in trecho
    assert 'approved=True' in trecho  # segue sem vetar
    assert "'sombra_vetaria'" in src  # allowlist do cycle-log
    assert "safe['mono_ns'] = int(monotonic()" in src  # issue 432
