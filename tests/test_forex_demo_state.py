"""Restored host projection must not mutate databases or imply live trading.

Frente 3 lote 3: o host DEMO legado e a fila shadow sairam; o leitor
forex_demo_state continua vivo via painel para historico ja gravado.
O seed aqui grava as tabelas legadas direto (dado existente), sem host.
"""
import json
import sqlite3
from contextlib import closing
import pytest
from engine.storage.forex_demo_state import read_forex_demo_state

ENTRY_MS = 1700000000000
EVENT_ID = 'seed-event'


def seed(root, *, settled=True):
    db = root / 'forex_demo.sqlite'
    with closing(sqlite3.connect(db)) as conn:
        conn.execute('PRAGMA application_id=%d' % 0x46444858)
        conn.execute(
            'CREATE TABLE forex_shadow_pending(pair TEXT, entry_ms INTEGER,'
            ' expiry_ms INTEGER, team_side TEXT)')
        conn.execute(
            'CREATE TABLE forex_shadow_outbox(event_id TEXT, payload TEXT,'
            ' entry_ms INTEGER, delivered INTEGER)')
        conn.execute(
            'CREATE TABLE journal(id INTEGER, ts INTEGER, kind TEXT,'
            ' payload TEXT)')
        conn.execute(
            'INSERT INTO forex_shadow_pending VALUES(?,?,?,?)',
            ('frxGBPUSD', ENTRY_MS, ENTRY_MS + 900000, 'PUT'))
        if settled:
            payload = {
                'environment': 'demo',
                'hypothetical': True,
                'execution_allowed': False,
                'record_type': 'candle_settlement',
                'pair': 'frxEURUSD',
                'entry_epoch': ENTRY_MS // 1000,
                'code_hash': 'a' * 40,
                'comparisons': [
                    {'kind': 'team', 'side': 'CALL', 'result': 'win',
                     'profit': '0.85'},
                ],
            }
            conn.execute(
                'INSERT INTO forex_shadow_outbox VALUES(?,?,?,?)',
                (EVENT_ID, json.dumps(payload), ENTRY_MS, 1))
        conn.commit()
    return EVENT_ID if settled else None


def test_read_restored_acknowledged_history_and_pending_without_writes(tmp_path):
    event_id = seed(tmp_path, settled=True)
    before = (tmp_path / 'forex_demo.sqlite').read_bytes()
    one = read_forex_demo_state(tmp_path)
    two = read_forex_demo_state(tmp_path)
    assert one == two
    assert one['restored'] and one['read_only'] and not one['live'] and not one['execution_allowed']
    assert one['conta'] == 'DEMO' and one['source'] == 'local_shadow_history'
    assert one['settlement_event_count'] == one['pending_count'] == 1
    assert one['operations'][0]['operation_id'] == event_id + ':team'
    assert one['operations'][0]['result'] == 'win'
    assert one['pending'][0]['symbol'] == 'frxGBPUSD'
    assert one['pending'][0]['status'] == 'pending'
    assert before == (tmp_path / 'forex_demo.sqlite').read_bytes()
    with closing(sqlite3.connect('file:' + str(tmp_path / 'forex_demo.sqlite') + '?mode=ro', uri=True)) as conn:
        assert conn.execute('SELECT delivered FROM forex_shadow_outbox').fetchall() == [(1,)]
        assert conn.execute('SELECT count(*) FROM forex_shadow_pending').fetchone()[0] == 1
    assert not one['truncated']


@pytest.mark.parametrize('limit', [0, 101, True, '50', None])
def test_invalid_limit_before_open(tmp_path, limit):
    with pytest.raises(ValueError, match='invalid_limit'):
        read_forex_demo_state(tmp_path, limit=limit)
    assert not list(tmp_path.iterdir())


def test_missing_and_foreign_database_are_not_created_or_migrated(tmp_path):
    with pytest.raises(ValueError, match='host_database_required'):
        read_forex_demo_state(tmp_path)
    assert not list(tmp_path.iterdir())
    db = tmp_path / 'forex_demo.sqlite'
    with closing(sqlite3.connect(db)) as conn:
        conn.execute('CREATE TABLE untouched(value)')
        conn.commit()
    before = db.read_bytes()
    with pytest.raises(ValueError, match='foreign_database'):
        read_forex_demo_state(tmp_path)
    assert db.read_bytes() == before


def test_symlink_root_rejected(tmp_path):
    actual = tmp_path / 'actual'
    actual.mkdir()
    seed(actual, settled=True)
    alias = tmp_path / 'alias'
    alias.symlink_to(actual, target_is_directory=True)
    with pytest.raises(ValueError, match='symlink_forbidden'):
        read_forex_demo_state(alias)


def test_corrupt_payload_fails_closed_without_ack(tmp_path):
    seed(tmp_path, settled=True)
    db = tmp_path / 'forex_demo.sqlite'
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("UPDATE forex_shadow_outbox SET payload='{}'")
        conn.commit()
    before = db.read_bytes()
    with pytest.raises(ValueError, match='demo_shadow_only'):
        read_forex_demo_state(tmp_path)
    assert db.read_bytes() == before
