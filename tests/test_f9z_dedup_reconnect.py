# f9z (Driver 12:40; decisão registrada): com o reset PROATIVO de episodio
# (f9x) o numero da tentativa volta a 1 no episodio novo; a dedup do
# FEED_RECONNECT so pelo numero SUBCONTAVA o evento (FEED_RESUBSCRIBE
# conn_seq 2 as 12:35:26 sem FEED_RECONNECT). A chave agora e
# (episodio, tentativa). Regressao: reset de episodio com tentativa
# repetida DEVE emitir o evento.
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
    return [json.loads(ln) for ln in
            path.read_text(encoding='utf-8').splitlines() if ln.strip()]


def test_reset_de_episodio_com_tentativa_repetida_emite(tmp_path):
    feed = _Feed(1700000001)
    diag = {'reconnect_attempt': 2, 'reconnect_episodio': 1}

    def mutate(n):
        if n == 1:
            # reset de episodio (f9x): a tentativa 2 se repete no
            # episodio 2 com tick novo
            diag['reconnect_episodio'] = 2
            feed.tick_epoch = 1700000002
        elif n == 2:
            feed.tick_epoch = 1700000003  # mesmo (episodio, tentativa)

    lines = _run_watch(tmp_path, feed, diag, mutate=mutate, rounds=3)
    events = [ln for ln in lines if ln['type'] == 'FEED_RECONNECT']
    assert [e['attempt'] for e in events] == [2, 2]
    assert [e['episodio'] for e in events] == [1, 2]
    assert all(e['status'] == 'CONNECTED' for e in events)
    ticks = [ln for ln in lines if ln['type'] == 'FEED_TICK']
    assert len(ticks) == 3


def test_mesmo_episodio_mesma_tentativa_nao_duplica(tmp_path):
    feed = _Feed(1700000001)
    diag = {'reconnect_attempt': 2, 'reconnect_episodio': 1}

    def mutate(n):
        feed.tick_epoch = 1700000001 + n

    lines = _run_watch(tmp_path, feed, diag, mutate=mutate, rounds=3)
    events = [ln for ln in lines if ln['type'] == 'FEED_RECONNECT']
    assert len(events) == 1
    assert events[0]['episodio'] == 1
    assert events[0]['attempt'] == 2
