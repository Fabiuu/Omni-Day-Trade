import sqlite3
from pathlib import Path
import pytest
from engine.jobs.forex_shadow_queue import ForexShadowQueue
from engine.storage.forex_shadow_json_export import export_shadow_operations
from engine.storage.forex_operation_json import load_operation
from test_forex_shadow_queue import ENTRY_MS, EXPIRY_MS, OPEN_ASOF_MS, _candles_for


@pytest.mark.parametrize('side', ['CALL', None])
def test_queue_restart_to_immutable_demo_json_without_ack(tmp_path,side):
    db=tmp_path/'queue.sqlite'
    conn=sqlite3.connect(db)
    queue=ForexShadowQueue(conn)
    queue.enqueue(signal_id='json-test',pair='frxEURUSD',entry_ms=ENTRY_MS,
        team_side=side,team_reason=None if side else 'no_quorum',payout_total_config='1.85',
        code_hash='a'*40,open_asof_ms=OPEN_ASOF_MS)
    conn.close()
    conn=sqlite3.connect(db)
    queue=ForexShadowQueue(conn)
    assert len(queue.pending())==1
    queue.advance('frxEURUSD',EXPIRY_MS,_candles_for('frxEURUSD','1.0','1.1'))
    original=queue.outbox()
    destination=tmp_path/'json'
    result=export_shadow_operations(queue,destination)
    assert result['acknowledged'] is False
    assert result['execution_allowed'] is False
    assert queue.outbox()==original
    assert result['written_or_existing']==(1 if side else 0)
    assert result['skipped_without_direction']==(0 if side else 1)
    if side:
        path=Path(result['paths'][0]);before=path.read_bytes()
        value=load_operation(destination,conta='DEMO',operation_id=original[0]['event_id']+':team')
        assert value['result']=='win'
        assert value['profit']==pytest.approx(0.85)
        assert value['confidence'] is None
        assert value['provenance']=='hypothetical'
        assert not (destination/'REAL').exists()
        conn.close();conn=sqlite3.connect(db);queue=ForexShadowQueue(conn)
        assert export_shadow_operations(queue,destination)['paths']==result['paths']
        assert path.read_bytes()==before
    conn.close()
