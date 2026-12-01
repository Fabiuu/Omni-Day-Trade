"""Testes offline do emissor FEED_TICK (emenda roteiro v13, opt-in
--feed-tick-log): sem rede, sem Windows, sem websocket real.

FEED_TICK e o evento publico de feed pronto lido pelo controlador do
ensaio 3: UMA linha JSON por tick NOVO por simbolo em
work_root/feed-ticks.jsonl, com symbol, tick_epoch, tick_age_s, pid,
boot_epoch e run_id (env ODT_RUN_ID; vazio fora do supervisor). Linhas
de startup_drain/gates do cycle-log NAO provam tick e nao podem aparecer
aqui.
"""
import asyncio
import json
import os

import pytest

import scripts.aceite_1_live_demo as runner


class FakeFeed:
    """Snapshot controlado: last_tick=(epoch, quote) ou None."""

    def __init__(self, symbol):
        self.symbol = symbol
        self.tick = None
        self.tick_age = None
        self.fail = False

    def snapshot(self, now_epoch, monotonic_now):
        if self.fail:
            raise RuntimeError('snapshot down')
        return dict(symbol=self.symbol, last_tick=self.tick,
                    tick_age_s=self.tick_age)


def _mk_sleep(events, stop_flag, max_ticks=50):
    """sleep fake: avanca um contador; para o loop no limite de seguranca."""
    state = {'n': 0}

    async def _sleep(_s):
        state['n'] += 1
        if state['n'] >= max_ticks:
            stop_flag['stop'] = True
    return _sleep


def _read_lines(path):
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding='utf-8').splitlines()
            if l.strip()]


@pytest.mark.asyncio
async def test_sem_tick_sem_linha(tmp_path):
    stop = {'stop': False}
    feeds = {'R_100': FakeFeed('R_100')}
    await runner._feed_tick_watch(feeds, tmp_path, stop, monotonic=lambda: 1.0,
                                  utc=lambda: 1000.0,
                                  sleep=_mk_sleep(None, stop, max_ticks=3))
    assert _read_lines(tmp_path / 'feed-ticks.jsonl') == []


@pytest.mark.asyncio
async def test_tick_novo_emite_uma_linha_completa(tmp_path):
    stop = {'stop': False}
    feed = FakeFeed('R_100')
    feed.tick = (1700000001, '123.45')
    feed.tick_age = 0.4
    feeds = {'R_100': feed}
    await runner._feed_tick_watch(feeds, tmp_path, stop, monotonic=lambda: 1.0,
                                  utc=lambda: 1700000002.0,
                                  sleep=_mk_sleep(None, stop, max_ticks=3))
    lines = _read_lines(tmp_path / 'feed-ticks.jsonl')
    assert len(lines) == 1
    row = lines[0]
    assert row['type'] == 'FEED_TICK'
    assert row['symbol'] == 'R_100'
    assert row['tick_epoch'] == 1700000001
    assert row['tick_age_s'] == 0.4
    assert row['pid'] == os.getpid()
    assert row['boot_epoch'] == 1700000002.0
    assert row['emitted_epoch'] == 1700000002.0
    assert row['run_id'] == ''  # sem ODT_RUN_ID no ambiente do pytest


@pytest.mark.asyncio
async def test_mesmo_epoch_nao_duplica(tmp_path):
    stop = {'stop': False}
    feed = FakeFeed('R_100')
    feed.tick = (1700000001, '1')
    feeds = {'R_100': feed}
    await runner._feed_tick_watch(feeds, tmp_path, stop, monotonic=lambda: 1.0,
                                  utc=lambda: 1700000002.0,
                                  sleep=_mk_sleep(None, stop, max_ticks=4))
    assert len(_read_lines(tmp_path / 'feed-ticks.jsonl')) == 1


@pytest.mark.asyncio
async def test_segundo_tick_segunda_linha(tmp_path):
    stop = {'stop': False}
    feed = FakeFeed('R_100')
    feed.tick = (1700000001, '1')
    feeds = {'R_100': feed}

    async def sleep_tick(_s):
        # no 2o poll chega um tick NOVO; no 3o para
        sleep_tick.n += 1
        if sleep_tick.n == 2:
            feed.tick = (1700000003, '2')
        if sleep_tick.n >= 4:
            stop['stop'] = True
    sleep_tick.n = 0
    await runner._feed_tick_watch(feeds, tmp_path, stop, monotonic=lambda: 1.0,
                                  utc=lambda: 1700000002.0, sleep=sleep_tick)
    lines = _read_lines(tmp_path / 'feed-ticks.jsonl')
    assert [l['tick_epoch'] for l in lines] == [1700000001, 1700000003]


@pytest.mark.asyncio
async def test_duas_tentativas_mesmo_arquivo_append(tmp_path):
    # tentativa 1 grava; "relancamento" reabre o MESMO arquivo (append) e
    # acrescenta sem apagar — a correlacao attempt<->pid e do controlador.
    stop1 = {'stop': False}
    feed1 = FakeFeed('R_100')
    feed1.tick = (1700000001, '1')
    await runner._feed_tick_watch({'R_100': feed1}, tmp_path, stop1,
                                  monotonic=lambda: 1.0,
                                  utc=lambda: 1700000002.0,
                                  sleep=_mk_sleep(None, stop1, max_ticks=2))
    stop2 = {'stop': False}
    feed2 = FakeFeed('R_100')
    feed2.tick = (1700000050, '2')
    await runner._feed_tick_watch({'R_100': feed2}, tmp_path, stop2,
                                  monotonic=lambda: 1.0,
                                  utc=lambda: 1700000051.0,
                                  sleep=_mk_sleep(None, stop2, max_ticks=2))
    lines = _read_lines(tmp_path / 'feed-ticks.jsonl')
    assert [l['tick_epoch'] for l in lines] == [1700000001, 1700000050]
    assert lines[0]['boot_epoch'] != lines[1]['boot_epoch']


@pytest.mark.asyncio
async def test_run_id_vem_da_env_por_tentativa(tmp_path, monkeypatch):
    # decisão registrada: o supervisor exporta ODT_RUN_ID por tentativa e o
    # emissor grava na linha FEED_TICK — o gatilho filtra por ele.
    stop1 = {'stop': False}
    feed1 = FakeFeed('R_100')
    feed1.tick = (1700000001, '1')
    monkeypatch.setenv('ODT_RUN_ID', 'trial-x-a001')
    await runner._feed_tick_watch({'R_100': feed1}, tmp_path, stop1,
                                  monotonic=lambda: 1.0,
                                  utc=lambda: 1700000002.0,
                                  sleep=_mk_sleep(None, stop1, max_ticks=2))
    stop2 = {'stop': False}
    feed2 = FakeFeed('R_100')
    feed2.tick = (1700000050, '2')
    monkeypatch.setenv('ODT_RUN_ID', 'trial-x-a002')
    await runner._feed_tick_watch({'R_100': feed2}, tmp_path, stop2,
                                  monotonic=lambda: 1.0,
                                  utc=lambda: 1700000051.0,
                                  sleep=_mk_sleep(None, stop2, max_ticks=2))
    lines = _read_lines(tmp_path / 'feed-ticks.jsonl')
    assert [l['run_id'] for l in lines] == ['trial-x-a001',
                                            'trial-x-a002']


@pytest.mark.asyncio
async def test_run_id_ausente_emite_vazio(tmp_path, monkeypatch):
    # Sem ODT_RUN_ID o campo existe e vale '' — o controlador so aceita
    # linha com o run_id da tentativa, entao linha sem supervisor nunca
    # casa por acidente.
    monkeypatch.delenv('ODT_RUN_ID', raising=False)
    stop = {'stop': False}
    feed = FakeFeed('R_100')
    feed.tick = (1700000001, '1')
    await runner._feed_tick_watch({'R_100': feed}, tmp_path, stop,
                                  monotonic=lambda: 1.0,
                                  utc=lambda: 1700000002.0,
                                  sleep=_mk_sleep(None, stop, max_ticks=2))
    lines = _read_lines(tmp_path / 'feed-ticks.jsonl')
    assert len(lines) == 1
    assert lines[0]['run_id'] == ''


@pytest.mark.asyncio
async def test_multiplos_simbolos_independentes(tmp_path):
    stop = {'stop': False}
    f1 = FakeFeed('R_100'); f1.tick = (1700000001, '1')
    f2 = FakeFeed('R_75'); f2.tick = (1700000002, '2')
    feeds = {'R_100': f1, 'R_75': f2}
    await runner._feed_tick_watch(feeds, tmp_path, stop, monotonic=lambda: 1.0,
                                  utc=lambda: 1700000003.0,
                                  sleep=_mk_sleep(None, stop, max_ticks=2))
    lines = _read_lines(tmp_path / 'feed-ticks.jsonl')
    assert {(l['symbol'], l['tick_epoch']) for l in lines} == {
        ('R_100', 1700000001), ('R_75', 1700000002)}


@pytest.mark.asyncio
async def test_snapshot_quebrado_nao_derruba_nem_emite(tmp_path):
    stop = {'stop': False}
    feed = FakeFeed('R_100')
    feed.fail = True
    feeds = {'R_100': feed}
    diag = {}
    await runner._feed_tick_watch(feeds, tmp_path, stop, monotonic=lambda: 1.0,
                                  utc=lambda: 1000.0,
                                  sleep=_mk_sleep(None, stop, max_ticks=3),
                                  diag=diag)
    assert _read_lines(tmp_path / 'feed-ticks.jsonl') == []
    # snapshot ruim NAO e falha de escrita: nada e registrado no diag
    assert 'feed_tick_watch' not in diag


@pytest.mark.asyncio
async def test_falha_de_escrita_fail_closed(tmp_path):
    stop = {'stop': False}
    feed = FakeFeed('R_100')
    feed.tick = (1700000001, '1')
    diag = {}
    alvo = tmp_path / 'sem-permissao' / 'sub'  # open() falha: diretorio ausente
    # work_root e criado pelo runner real; aqui a ausencia forca o erro de IO
    import shutil
    shutil.rmtree(alvo, ignore_errors=True)
    await runner._feed_tick_watch({'R_100': feed}, alvo, stop,
                                  monotonic=lambda: 1.0, utc=lambda: 1.0,
                                  sleep=_mk_sleep(None, stop), diag=diag)
    assert stop['stop'] is True
    assert diag.get('feed_tick_watch') == 'FileNotFoundError'


@pytest.mark.asyncio
async def test_linhas_json_ordenadas_e_ascii(tmp_path):
    stop = {'stop': False}
    feed = FakeFeed('R_100')
    feed.tick = (1700000001, '1')
    await runner._feed_tick_watch({'R_100': feed}, tmp_path, stop,
                                  monotonic=lambda: 1.0,
                                  utc=lambda: 1700000002.0,
                                  sleep=_mk_sleep(None, stop, max_ticks=2))
    raw = (tmp_path / 'feed-ticks.jsonl').read_text(encoding='utf-8')
    line = raw.splitlines()[0]
    assert line == json.dumps(json.loads(line), allow_nan=False,
                              sort_keys=True)
    raw.encode('ascii')  # sem caracter fora de ASCII
