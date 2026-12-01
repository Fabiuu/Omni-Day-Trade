"""v22x37zj (decisão registrada): painel e relatorio leem os dois bancos
(DEMO e REAL), sempre separados; DEMO byte-identico."""
import sqlite3
from tests.test_launcher_demo_continuo import _cfg
from scripts.launcher_demo_continuo import (_montar_state_payload,
                                            _grava_state_json)
from engine.application import forex_demo_relay as relay

T = 1795432000


def _db(p, lucros, epoch=T - 60):
    c = sqlite3.connect(p)
    c.execute('create table order_intents(state, settle_profit, settle_epoch)')
    c.executemany('insert into order_intents values(?,?,?)',
                  [('settled', v, epoch) for v in lucros])
    c.commit()
    c.close()


def test_payload_separa_stats_demo_e_real(tmp_path):
    cfg = _cfg(tmp_path)
    _db(tmp_path / 'db.sqlite', [0.9, -1.0, 0.9])
    _db(tmp_path / 'db-real.sqlite', [3.15, -3.5])
    p = _montar_state_payload(cfg, agora=lambda: float(T))
    assert p['stats_dia']['trades_dia'] == 3 if p['stats_dia'] else True
    r = p['stats_dia_real']
    assert r['trades_dia'] == 2 and r['wins_dia'] == 1 and r['losses_dia'] == 1
    assert r['resultado_dia'] == round(3.15 - 3.5, 2)
    assert p['conta'] == 'DEMO'


def test_sem_banco_real_fica_none(tmp_path):
    cfg = _cfg(tmp_path)
    p = _montar_state_payload(cfg, agora=lambda: float(T))
    assert p['stats_dia_real'] is None and p['contrato_aberto_real'] is None


def test_relay_expoe_stats_real_separado(tmp_path):
    cfg = _cfg(tmp_path)
    _db(tmp_path / 'db-real.sqlite', [3.15])
    work = tmp_path / 'work'
    _grava_state_json(work, _montar_state_payload(cfg, agora=lambda: float(T)))
    st = relay.montar_status(work, utc=lambda: float(T))
    assert st['stats_dia_real']['trades_dia'] == 1
    assert st['stats_dia'] is None or st['stats_dia']['trades_dia'] != 1
    assert st['contrato_aberto_real'] is None


def test_relatorio_tem_secao_real_separada(tmp_path):
    from datetime import datetime, timezone
    from engine.storage.db import SCHEMA_PATH
    from scripts.report_8h import generate
    now = datetime(2026, 11, 7, 11, 0, tzinfo=timezone.utc)
    for nome in ('t.db', 't-real.db'):
        c = sqlite3.connect(tmp_path / nome)
        c.executescript(SCHEMA_PATH.read_text())
        c.commit()
        c.close()
    com = generate(str(tmp_path / 't.db'), 8, str(tmp_path / 'r1'), now=now)
    txt = com.read_text(encoding='utf-8')
    assert '=== CONTA REAL (banco t-real.db) ===' in txt
    assert txt.index('SOMBRA/DEMO') < txt.index('=== CONTA REAL')
    (tmp_path / 't-real.db').unlink()
    sem = generate(str(tmp_path / 't.db'), 8, str(tmp_path / 'r2'), now=now)
    assert 'CONTA REAL' not in sem.read_text(encoding='utf-8')
