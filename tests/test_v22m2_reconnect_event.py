# v22m2 (Driver 19:22, item 1 do controlador de queda): o emissor
# FEED_TICK passa a emitir FEED_RECONNECT CONNECTED quando um tick novo
# volta a fluir com diag['reconnect_attempt']>=2. Tick sozinho NAO prova
# reconnect; o controlador exige evento com attempt>=2 + tick pos-corte.
import asyncio
import importlib.util
import json

spec = importlib.util.spec_from_file_location(
    'aceite_1_live_demo', 'scripts/aceite_1_live_demo.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class _Feed:
    def __init__(self, tick_epoch):
        self.tick_epoch = tick_epoch

    def snapshot(self, utc_now, mono_now):
        return {'last_tick': (self.tick_epoch, 1.2), 'tick_age_s': 1}


def _run_watch(tmp_path, feed, diag, mutate=None, rounds=2):
    stop_flag = {'stop': False}
    calls = {'n': 0}

    async def sleep(_s):
        calls['n'] += 1
        if mutate is not None:
            mutate(calls['n'])
        if calls['n'] >= rounds:
            stop_flag['stop'] = True
        await asyncio.sleep(0)

    asyncio.run(runner._feed_tick_watch(
        {'frxEURUSD': feed}, tmp_path, stop_flag,
        monotonic=lambda: 100.0, utc=lambda: 1700000000.0,
        sleep=sleep, interval_s=0.001, diag=diag))
    path = tmp_path / 'feed-ticks.jsonl'
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_reconnect_event_emitted_with_attempt_ge_2(tmp_path):
    lines = _run_watch(tmp_path, _Feed(1700000000),
                       {'reconnect_attempt': 2})
    kinds = [line['type'] for line in lines]
    assert 'FEED_RECONNECT' in kinds
    event = lines[kinds.index('FEED_RECONNECT')]
    assert event['status'] == 'CONNECTED'
    assert event['source'] == 'feed_pump'
    assert event['attempt'] == 2
    assert event['monotonic_s'] == 100.0
    assert 'pid' in event and 'run_id' in event and 'emitted_epoch' in event
    # O evento vem ANTES do primeiro tick que o comprova.
    assert kinds.index('FEED_RECONNECT') < kinds.index('FEED_TICK')


def test_no_reconnect_event_on_first_attempt(tmp_path):
    lines = _run_watch(tmp_path, _Feed(1700000000),
                       {'reconnect_attempt': 1})
    assert lines
    assert all(line['type'] == 'FEED_TICK' for line in lines)


def test_no_reconnect_event_without_diag(tmp_path):
    lines = _run_watch(tmp_path, _Feed(1700000000), None)
    assert lines
    assert all(line['type'] == 'FEED_TICK' for line in lines)


def test_one_event_per_attempt(tmp_path):
    feed = _Feed(1700000000)
    diag = {'reconnect_attempt': 2}

    def mutate(n):
        if n == 1:
            feed.tick_epoch += 1  # 2o tick, mesma tentativa: sem 2o evento
        elif n == 2:
            diag['reconnect_attempt'] = 3
            feed.tick_epoch += 1  # 3o tick, tentativa nova: 2o evento

    lines = _run_watch(tmp_path, feed, diag, mutate=mutate, rounds=3)
    events = [line for line in lines if line['type'] == 'FEED_RECONNECT']
    assert [event['attempt'] for event in events] == [2, 3]
