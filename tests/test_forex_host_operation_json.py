"""Offline host persistence boundary, never proof of broker operation."""
import sqlite3
from contextlib import closing
from pathlib import Path
import pytest
from engine.jobs.forex_demo_host import run_forex_demo, FOREX_HOST_APP_ID
from engine.jobs.forex_shadow_queue import ForexShadowQueue
from engine.storage.db import connect
from engine.storage.forex_operation_json import load_operation
from test_forex_demo_host import fixture
from test_forex_shadow_queue import ENTRY_MS, EXPIRY_MS, OPEN_ASOF_MS, _candles_for


def seed(root, *, settled):
    conn = connect(str(root / 'forex_demo.sqlite'))
    conn.execute(f'PRAGMA application_id={FOREX_HOST_APP_ID}')
    conn.commit()
    queue = ForexShadowQueue(conn)
    queue.enqueue(signal_id='host-json', pair='frxEURUSD', entry_ms=ENTRY_MS,
                  team_side='CALL', team_reason=None, payout_total_config='1.85',
                  code_hash='a'*40, open_asof_ms=OPEN_ASOF_MS)
    event_id = None
    if settled:
        queue.advance('frxEURUSD', EXPIRY_MS, _candles_for('frxEURUSD', '1.0', '1.1'))
        event_id = queue.outbox()[0]['event_id']
    conn.close()
    return event_id


async def host(root, **kwargs):
    import engine.storage.forex_shadow_json_export as exporter
    if kwargs.get('operation_json_enabled') is True:
        kwargs.setdefault('operation_json_exporter', exporter.export_shadow_operations)
    agents, client, _ = fixture()
    report = await run_forex_demo(root, agents=agents, packet_provider=lambda symbol: None,
                                 code_hash='b'*40, forex_payout_total_config=None, **kwargs)
    assert not client.calls
    assert report['execution_allowed'] is False
    return report


@pytest.mark.asyncio
async def test_host_autosaves_before_ack_and_reopens_without_duplicates(tmp_path):
    event_id = seed(tmp_path, settled=True)
    report = await host(tmp_path, operation_json_enabled=True)
    assert report['operation_json_enabled'] is True
    assert report['operation_json_path'] == str(tmp_path / 'operations')
    record = load_operation(tmp_path / 'operations', conta='DEMO', operation_id=event_id+':team')
    assert record['result'] == 'win' and record['confidence'] is None
    assert record['profit'] == pytest.approx(.85)
    assert record['code_hash'] == 'a'*40
    files = {p.relative_to(tmp_path): p.read_bytes() for p in (tmp_path/'operations').rglob('*.json')}
    assert len(files) == 1 and not (tmp_path/'operations'/'REAL').exists()
    jsonl = (tmp_path/'shadow_settlements.jsonl').read_bytes()
    reopened = await host(tmp_path, operation_json_enabled=True)
    assert reopened['shadow_completed_count'] == 0
    assert files == {p.relative_to(tmp_path): p.read_bytes() for p in (tmp_path/'operations').rglob('*.json')}
    assert (tmp_path/'shadow_settlements.jsonl').read_bytes() == jsonl
    with closing(sqlite3.connect(report['db_path'])) as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert conn.execute('SELECT delivered FROM forex_shadow_outbox').fetchall() == [(1,)]


@pytest.mark.asyncio
async def test_host_failed_json_does_not_ack_and_next_open_recovers(tmp_path, monkeypatch):
    import engine.storage.forex_shadow_json_export as exporter
    event_id = seed(tmp_path, settled=True)
    original = exporter.export_shadow_operations
    def fail(*args, **kwargs):
        raise OSError('fixture disk unavailable')
    monkeypatch.setattr(exporter, 'export_shadow_operations', fail)
    with pytest.raises(OSError, match='fixture disk unavailable'):
        await host(tmp_path, operation_json_enabled=True)
    with closing(sqlite3.connect(tmp_path/'forex_demo.sqlite')) as conn:
        assert conn.execute('SELECT delivered FROM forex_shadow_outbox').fetchall() == [(0,)]
    assert not (tmp_path/'shadow_settlements.jsonl').exists()
    monkeypatch.setattr(exporter, 'export_shadow_operations', original)
    report = await host(tmp_path, operation_json_enabled=True)
    assert report['shadow_completed_count'] == 1
    assert load_operation(tmp_path/'operations', conta='DEMO', operation_id=event_id+':team')['result'] == 'win'


@pytest.mark.asyncio
async def test_host_pending_survives_reopen_with_json_enabled(tmp_path):
    seed(tmp_path, settled=False)
    for _ in range(2):
        report = await host(tmp_path, operation_json_enabled=True)
        assert report['shadow_resumed_pending_count'] == report['shadow_pending_count'] == 1
    with closing(sqlite3.connect(tmp_path/'forex_demo.sqlite')) as conn:
        assert conn.execute('SELECT code_hash,payout_total_config FROM forex_shadow_pending').fetchall() == [('a'*40,'1.85')]
    assert not list((tmp_path/'operations').rglob('*.json'))


@pytest.mark.asyncio
async def test_host_default_leaves_new_json_disabled(tmp_path):
    seed(tmp_path, settled=True)
    report = await host(tmp_path)
    assert report['operation_json_enabled'] is False and report['operation_json_path'] is None
    assert not (tmp_path/'operations').exists()
    assert (tmp_path/'shadow_settlements.jsonl').exists()


@pytest.mark.asyncio
@pytest.mark.parametrize('value', [1, 'true', None, []])
async def test_host_rejects_non_bool_before_files(tmp_path, value):
    with pytest.raises(ValueError, match='operation_json_enabled'):
        await host(tmp_path, operation_json_enabled=value)
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_enabled_host_requires_explicit_exporter_before_files(tmp_path):
    agents, _, _ = fixture()
    with pytest.raises(ValueError, match='operation_json_exporter'):
        await run_forex_demo(tmp_path, agents=agents, packet_provider=lambda symbol: None,
                             operation_json_enabled=True)
    assert not list(tmp_path.iterdir())
