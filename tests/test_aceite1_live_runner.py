"""Testes offline do runner live do aceite 1 (sem rede, sem Windows, sem LLM real)."""
import asyncio
import json
import sqlite3
from decimal import Decimal

import pytest

import scripts.aceite_1_live_demo as runner


class FakeLlm:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        if self.fail:
            raise RuntimeError('llm down')
        return '{"direction":"CALL","confidence":0.9,"rationale":"fixture"}'


class FakeSession:
    def __init__(self, verified=True):
        self.verified = verified
        self.closed = False

    async def connect_and_verify(self):
        if not self.verified:
            raise runner.DemoReadOnlyError()
        return dict(environment='demo', currency='USD', verified=True, can_buy=False)

    async def balance(self):
        return dict(environment='demo', currency='USD', balance='10000', can_buy=False)

    async def proposal(self, *, symbol, direction):
        return dict(environment='demo', symbol=symbol, direction=direction,
                    ask_price='1', payout='1.9', duration_s=900, can_buy=False)

    def stop(self):
        pass

    async def close(self):
        self.closed = True


class FakeFeed:
    def snapshot(self, now_epoch, now_mono):
        return dict(snapshot_status='unavailable', candle_batch=None,
                    tick_age_s=None, candle_age_s=None)


async def fake_pump(feeds, stop_flag):
    while not stop_flag['stop']:
        await asyncio.sleep(0.05)


def fake_calendar():
    class C:
        async def refresh(self):
            pass

        def get(self):
            return None
    return C()


def base_args(tmp_path, extra=()):
    return ['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
            '--pin', 'DOTFIXTURE', '--llm-service', 'lsvc', '--llm-username', 'lusr',
            '--db-path', str(tmp_path / 'a.sqlite'), '--work-root', str(tmp_path / 'work'),
            '--max-minutes', '1', *extra]


def factories(session=None, llm=None):
    return dict(session_factory=lambda args: session or FakeSession(),
                llm_factory=lambda args: llm or FakeLlm(),
                calendar_factory=fake_calendar, sleep=asyncio.sleep,
                feed_pump=fake_pump, feeds_factory=lambda: {s: FakeFeed() for s in runner.PAIRS})


@pytest.mark.asyncio
async def test_disabled_flag_touches_nothing(tmp_path, capsys):
    code = await runner.run(**factories(), argv=[])
    assert code == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'disabled'
    assert not tmp_path.exists() or list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_missing_llm_config_refused(tmp_path, capsys):
    argv = ['--aceite1-live-demo', '--service', 'svc', '--username', 'usr', '--pin', 'DOTFIXTURE']
    code = await runner.run(**factories(), argv=argv)
    assert code == 2
    assert json.loads(capsys.readouterr().out)['status'] == 'llm_config_missing'


@pytest.mark.asyncio
async def test_llm_ping_failure_degrades_sem_derrubar(tmp_path, capsys):
    # v22x4 (decisão registrada): llm_unavailable NUNCA derruba o runner -
    # o ping falho vira evento LLM_UNAVAILABLE_STARTUP e o robo segue
    # com abstencoes (antes: rc 1 llm_unavailable). Relogio fake: o
    # pacing da janela nao corre em tempo real.
    clock = {'t': 1000770.0}

    async def fake_sleep(d):
        if d != 1:
            clock['t'] += max(d, .001)
        await asyncio.sleep(0)

    kw = factories(llm=FakeLlm(fail=True))
    kw.update(sleep=fake_sleep, utc=lambda: clock['t'],
              monotonic=lambda: clock['t'],
              now_ms=lambda: int(clock['t'] * 1000))
    code = await runner.run(**kw, argv=base_args(tmp_path))
    out = capsys.readouterr().out
    eventos = [json.loads(l) for l in out.splitlines() if l.startswith('{')]
    alvo = [e for e in eventos if e.get('type') == 'LLM_UNAVAILABLE_STARTUP']
    assert len(alvo) == 1 and alvo[0]['error_class'] == 'RuntimeError'
    assert code != 1


@pytest.mark.asyncio
async def test_non_demo_session_blocked(tmp_path, capsys):
    code = await runner.run(**factories(session=FakeSession(verified=False)),
                            argv=base_args(tmp_path))
    assert code == 1
    out = json.loads(capsys.readouterr().out)
    assert out['status'] == 'session_failed' and out['orders_sent'] == 0


@pytest.mark.asyncio
async def test_no_signal_documented_with_unavailable_feeds(tmp_path, capsys):
    code = await runner.run(**factories(), argv=base_args(tmp_path, ('--max-minutes', '1')))
    out = json.loads(capsys.readouterr().out)
    assert code == 8 and out['status'] == 'no_signal_documented' and out['orders_sent'] == 0  # v22x3: rc 8 (decisão registrada)


@pytest.mark.asyncio
async def test_owner_stop_sentinel_exits_4(tmp_path, capsys):
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'STOP').write_text('stop', encoding='ascii')
    code = await runner.run(**factories(), argv=base_args(tmp_path))
    out = json.loads(capsys.readouterr().out)
    assert code == 4 and out['status'] == 'stopped_by_owner' and out['orders_sent'] == 0


@pytest.mark.asyncio
async def test_halt_sistema_sentinel_exits_4_com_rotulo_proprio(tmp_path, capsys):
    # v22x16 (decisão registrada): parada pela sentinela HALT_SISTEMA sai
    # com rotulo halt_sistema (nao stopped_by_owner), mesmo rc 4.
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'HALT_SISTEMA').write_text('{"motivo":"watchdog"}',
                                       encoding='utf-8')
    code = await runner.run(**factories(), argv=base_args(tmp_path))
    out = json.loads(capsys.readouterr().out)
    assert code == 4 and out['status'] == 'halt_sistema' and out['orders_sent'] == 0


def test_scope_and_stamps_shapes():
    scope = runner._scope('frxEURUSD', 1000, 7, 9)
    assert scope['environment'] == 'demo' and scope['duration_s'] == 900
    assert scope['decision_id'] == '7' and scope['signal_id'] == '9'
    records = {'a': {'status': 'available'}, 'b': {'status': 'unavailable'}}
    stamps = runner._stamps(records, 1000)
    assert len(stamps) == 1 and stamps[0].role == 'a'
    assert stamps[0].as_of_ms <= 1000 <= stamps[0].expires_ms


def test_persist_decision_row_shape(tmp_path):
    conn = sqlite3.connect(str(tmp_path / 'x.sqlite'), isolation_level=None)
    conn.executescript(runner.SCHEMA_SQL.read_text(encoding='utf-8'))
    sid, did = runner._persist_decision(conn, symbol='frxEURUSD', direction='CALL',
                                        payout=1.9, epoch=100, now_ms=100000,
                                        stake_usd=Decimal('1'))
    row = conn.execute(
        'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
        'd.duration_s,d.approved,d.stake FROM decisions d JOIN signals s'
        ' ON s.id=d.signal_id WHERE d.id=?', (did,)).fetchone()
    assert row == (did, sid, 'frxEURUSD', 100, 'CALL', 1.9, 900, 1, 1)
    conn.close()


@pytest.mark.asyncio
async def test_encerrar_runner_arquivo_exits_0_shutdown_endpoint(tmp_path, capsys):
    # v22x36y (decisão registrada): o arquivo ENCERRAR_RUNNER (endpoint
    # de shutdown do stop-server) encerra o runner gracioso: rc 0,
    # rotulo shutdown_endpoint (NAO stopped_by_owner), sem ordens.
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'ENCERRAR_RUNNER').write_text('shutdown\n', encoding='ascii')
    code = await runner.run(**factories(), argv=base_args(tmp_path))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out['status'] == 'shutdown_endpoint'
    assert out['orders_sent'] == 0


@pytest.mark.asyncio
async def test_encerrar_runner_cancela_espera_do_candle_em_menos_de_10s(tmp_path, capsys):
    # v22x36zg (Driver 23:33): ENCERRAR_RUNNER gravado DURANTE a espera
    # longa do candle cancela a espera de verdade - saida em <10s
    # (antes: o await sleep(wait_s) seguia ate o fim; no b369 a arvore
    # ficou viva ~120s apos o shutdown). Relogio utc congelado a 75s da
    # borda => espera longa de 15s reais sem o fix. NAO e o bug do
    # HALT_SISTEMA (v22x16: rotulo/rc da saida; mecanismo diferente -
    # HALT arma o kill persistente do dono via _owner_stop).
    import time
    utc0 = 1795600000 - (1795600000 % 900) + 825  # borda exata em +75s
    work = tmp_path / 'work'
    work.mkdir()
    estado = {}
    real_sleep = asyncio.sleep

    async def sleep_spy(d):
        if asyncio.current_task() is estado.get('tarefa') and d >= 0.5:
            estado['na_espera'] = True
        await real_sleep(d)

    kw = factories()
    kw.update(utc=lambda: float(utc0), sleep=sleep_spy)
    tarefa = asyncio.ensure_future(runner.run(**kw, argv=base_args(tmp_path)))
    estado['tarefa'] = tarefa
    for _ in range(200):
        if estado.get('na_espera'):
            break
        await asyncio.sleep(0.05)
    assert estado.get('na_espera'), 'runner nao entrou na espera do candle'
    t0 = time.monotonic()
    (work / 'ENCERRAR_RUNNER').write_text('shutdown\n', encoding='ascii')
    code = await asyncio.wait_for(tarefa, timeout=12)
    decorrido = time.monotonic() - t0
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out['status'] == 'shutdown_endpoint'
    assert decorrido < 10


@pytest.mark.asyncio
async def test_encerrar_durante_reconnect_sai_em_menos_de_10s():
    # v22x36zk (decisão registrada): ENCERRAR_RUNNER com o runner DENTRO
    # do reconnect/backoff (sonda abortada -> _reconecta_e_concilia)
    # cancela a cadeia e sai em <10s. No dry f30d9141 a arvore ficou
    # 134s viva apos o ENCERRAR porque so o _sleep_fatiado consultava
    # o stop_flag. Red: sem o _await_com_stop o await do reconnect
    # pendurado nunca retorna.
    import time

    class SessaoPendurada:
        async def connect_and_verify(self):
            await asyncio.sleep(300)

    stop_flag = {'stop': False}
    t0 = time.monotonic()
    tarefa = asyncio.ensure_future(runner._await_com_stop(
        runner._session_reconnect(SessaoPendurada(), sleep=asyncio.sleep),
        stop_flag))
    await asyncio.sleep(0.2)
    stop_flag['stop'] = True
    res, parou = await asyncio.wait_for(tarefa, timeout=10)
    decorrido = time.monotonic() - t0
    assert parou is True and res is None
    assert decorrido < 10


@pytest.mark.asyncio
async def test_await_com_stop_sem_stop_devolve_o_valor():
    # v22x36zk: sem stop a corrida devolve o resultado da tarefa
    # byte-equivalente (valor, False) - caminho normal intacto.
    async def corre():
        await asyncio.sleep(0.05)
        return 42
    res, parou = await runner._await_com_stop(corre(), {'stop': False})
    assert (res, parou) == (42, False)


@pytest.mark.asyncio
async def test_await_com_stop_cancela_coleta_pendurada():
    # v22x36zk: coleta pos-candle pendurada (LLM sem resposta) cede ao
    # stop_flag em <10s - o cancelamento NUNCA vira retentativa.
    import time

    async def coleta_pendurada():
        await asyncio.sleep(300)

    stop_flag = {'stop': False}
    t0 = time.monotonic()
    tarefa = asyncio.ensure_future(
        runner._await_com_stop(coleta_pendurada(), stop_flag))
    await asyncio.sleep(0.2)
    stop_flag['stop'] = True
    res, parou = await asyncio.wait_for(tarefa, timeout=10)
    assert time.monotonic() - t0 < 10
    assert parou is True and res is None
