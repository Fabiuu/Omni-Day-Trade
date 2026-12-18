from datetime import datetime, timezone, timedelta
import pytest
from engine.models import Mode
from engine.orchestrator import Orchestrator
from test_10_orquestrador import setup_db
from test_107_orchestrator_granularity import ShadowSpy, _insert_candles

BASE = 1_800_000_000
CLOSE = datetime.fromtimestamp(BASE + 80 * 60, timezone.utc)

async def cycle(conn, now):
    spy = ShadowSpy()
    orch = Orchestrator(Mode.OBSERVE, conn=conn, symbols=['R_100'], agents=[spy],
                        payout_provider=lambda _: .9, clock=now)
    await orch.run_cycle()
    return spy.seen

@pytest.mark.asyncio
async def test_future_rows_do_not_crowd_closed_history(tmp_path):
    conn = setup_db(tmp_path/'db')
    baseline = (await cycle(conn, CLOSE))[0]
    _insert_candles(conn, 'R_100', 60, int(CLOSE.timestamp()), 205, lambda i: 10000+i)
    actual = (await cycle(conn, CLOSE))[0]
    for key in ('close', 'returns', 'indicators'):
        assert actual[key] == baseline[key]
    conn.close()

@pytest.mark.asyncio
async def test_only_open_and_future_stops_before_snapshot(tmp_path):
    conn = setup_db(tmp_path/'db')
    spy = ShadowSpy()
    orch = Orchestrator(conn=conn, symbols=['R_100'], agents=[spy], clock=CLOSE-timedelta(seconds=4800))
    reads = []
    await orch.run_cycle()
    assert reads == []
    assert spy.seen == []
    for table in ('signals', 'votes', 'decisions'):
        assert conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] == 0
    conn.close()

@pytest.mark.asyncio
async def test_exact_close_boundary_and_one_second_before(tmp_path):
    conn = setup_db(tmp_path/'db')
    # The last row is still open a second before its scheduled close.
    before = (await cycle(conn, CLOSE-timedelta(seconds=1)))[0]
    boundary = (await cycle(conn, CLOSE))[0]
    assert before['close'] == 100 + 78 * .01
    assert boundary['close'] == 100 + 79 * .01
    assert len(before['returns']) == 78
    assert len(boundary['returns']) == 79
    conn.close()
