# v22m2f (decisão registrada): reconnect do feed com limite de
# TEMPO TOTAL (default 120s, configuravel) em vez de contagem de
# tentativas; OSError de rede (PermissionError/WinError 10013,
# ConnectionRefused/Reset, TimeoutError, socket.gaierror) e RETENTAVEL;
# fatal so erro de auth/token da Deriv. Esgotado o tempo -> excecao
# original sobe -> rc6 -> supervisor relanca (item 2 por tempo).
# Testes NOVOS; nenhum teste antigo alterado.
import asyncio
import random

import pytest

import scripts.aceite_1_live_demo as runner
from engine.deriv.reconexao import ReconnectPolicy


def _policy_tempo(max_total_s=120.0):
    return ReconnectPolicy(base_delay=1.0, max_delay=4.0, max_attempts=0,
                           jitter='full', max_total_s=max_total_s,
                           rng=random.Random(42))


async def _sem_espera(d):
    await asyncio.sleep(0)


def _mono_passo():
    t = {'v': 1000.0}
    def mono():
        t['v'] += 0.05  # cada leitura avanca 50ms (tempo de tentativa)
        return t['v']
    return mono


@pytest.mark.asyncio
async def test_permission_error_retentavel_e_conecta_na_quarta():
    """PermissionError (WSAEACCES do firewall no connect) nas 3
    primeiras tentativas, conecta na 4a — o que a (a) 21:44 precisava."""
    chamadas = []

    async def pump(feeds, stop, diag=None, **kw):
        chamadas.append(diag)
        if len(chamadas) < 4:
            raise PermissionError(10013, 'WSAEACCES')
        return 'ok'

    diag = {}
    res = await runner._feed_pump_supervised(
        {}, {'stop': False}, pump=pump, policy=_policy_tempo(),
        max_attempts=0, monotonic=_mono_passo(), sleep=_sem_espera,
        diag=diag)
    assert res == 'ok'
    assert len(chamadas) == 4
    log = diag['reconnect_attempts']
    assert [e['attempt'] for e in log] == [1, 2, 3]
    assert all(e['error_class'] == 'PermissionError' for e in log)
    assert all(0.0 <= e['wait_s'] <= 4.0 for e in log)
    assert log[0]['elapsed_s'] < log[1]['elapsed_s'] < log[2]['elapsed_s']


@pytest.mark.asyncio
async def test_oserrors_de_rede_sao_todos_retentaveis():
    import socket
    for exc in (PermissionError(10013, 'x'), ConnectionRefusedError('x'),
                ConnectionResetError('x'), TimeoutError('x'),
                socket.gaierror('x')):
        pol = _policy_tempo()
        assert pol.should_retry(1, exc), type(exc).__name__
        assert not pol.tempo_esgotado(0.0)


@pytest.mark.asyncio
async def test_exaustao_por_tempo_sobe_excecao_original():
    async def pump(feeds, stop, diag=None, **kw):
        raise PermissionError(10013, 'WSAEACCES')

    mono = _mono_passo()
    async def sleep_avanca(d):
        await asyncio.sleep(0)

    diag = {}
    with pytest.raises(PermissionError):
        await runner._feed_pump_supervised(
            {}, {'stop': False}, pump=pump,
            policy=_policy_tempo(max_total_s=1.0), max_attempts=0,
            monotonic=mono, sleep=sleep_avanca, diag=diag)
    assert diag['reconnect_attempts']  # trilha por tentativa existe


@pytest.mark.asyncio
async def test_erro_fatal_de_auth_nao_retenta_mesmo_no_modo_tempo():
    from engine.data.deriv_client import DerivError
    from engine.deriv.reconexao import _is_fatal_error
    # fatal = erro de auth/token da Deriv, NUNCA OSError de rede
    exc = DerivError('AuthorizationError', 'token recusado')
    chamadas = []

    async def pump(feeds, stop, diag=None, **kw):
        chamadas.append(1)
        raise exc

    with pytest.raises(DerivError):
        await runner._feed_pump_supervised(
            {}, {'stop': False}, pump=pump, policy=_policy_tempo(),
            max_attempts=0, monotonic=_mono_passo(), sleep=_sem_espera,
            diag={})
    assert len(chamadas) == 1
    assert _is_fatal_error(exc)
    assert not _is_fatal_error(PermissionError(10013, 'x'))


@pytest.mark.asyncio
async def test_runner_exaustao_por_tempo_eh_exit6(tmp_path, monkeypatch,
                                                  capsys):
    """Exaustao por TEMPO -> rc6 (o supervisor do ensaio relanca — lado
    PowerShell). Mesmo molde do test_11 pinado, mas com limite de tempo
    minusculo: MAIS de 3 tentativas provam que o limite nao e contagem.
    """
    import test_aceite1_fixes_driver as fixes
    import test_aceite1_live_dry_run as dry
    holder, clock = {}, {'t': 1000738.5}
    kw = fixes._integration_kwargs(tmp_path, monkeypatch, holder, clock,
                                   False)
    kw['monotonic'] = lambda: clock['t']
    kw['argv'] += ['--feed-reconnect', 'on', '--v20-smoke']
    attempts = []

    async def public_pump(feeds, stop, **opts):
        attempts.append(dict(opts))
        raise PermissionError(10013, 'WSAEACCES')

    monkeypatch.setattr(runner, '_feed_pump', public_pump)
    kw['feed_pump'] = public_pump
    supervised = runner._feed_pump_supervised

    def mono():
        # teto de 0.075s com passo 0.01: exaustao na 4a/5a
        # tentativa — TEMPO (0.075s), nao contagem (3)
        mono.v += 0.01
        return mono.v
    mono.v = 1000.0

    async def bounded(feeds, stop, **opts):
        async def no_wait(delay):
            await asyncio.sleep(0)
        # v22m2f3: watchdog_s=None — o relogio fake nao avanca em tempo
        # real e o wrapper do watchdog cede o loop entre tentativas.
        opts.update(policy=_policy_tempo(max_total_s=0.075), sleep=no_wait,
                    monotonic=mono, watchdog_s=None)
        return await supervised(feeds, stop, **opts)

    monkeypatch.setattr(runner, '_feed_pump_supervised', bounded)
    stop = {'stop': False}
    responder = asyncio.create_task(dry._responder(holder, stop, clock))
    try:
        code = await asyncio.wait_for(runner.run(**kw), 8)
    finally:
        stop['stop'] = True
        responder.cancel()
        await asyncio.gather(responder, return_exceptions=True)
    assert code == 6
    assert len(attempts) > 3  # tempo, nao contagem
    out = capsys.readouterr().out
    assert 'feed_pump_failed' in out
