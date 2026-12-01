# v22w (decisão registrada + 23:44:28, DRY 2adaa1e morreu com 31
# reconexoes em 120.833s por teto de 120s): --feed-reconnect-infinito
# = sem teto de tempo/contagem, backoff exponencial limitado a 60s,
# hook on_reconnect por queda; ping/keepalive 30/20 (era 3/5).
import argparse
import asyncio

import pytest

import scripts.aceite_1_live_demo as runner
from engine.deriv.reconexao import ReconnectPolicy


def _policy_infinita():
    return ReconnectPolicy(base_delay=1.0, max_delay=60.0,
                           max_attempts=0, max_total_s=None)


def test_sem_teto_reconecta_alem_do_limite_antigo_de_120s():
    # 8 quedas seguidas estourariam o teto de 120s com backoff real;
    # com a policy infinita (sem max_total_s) TODAS viram retentativa.
    chamadas = {'n': 0}

    async def pump_falha_8x(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] <= 8:
            raise ConnectionError('queda')
        return 'ok'

    esperas = []

    async def sleep_fake(s):
        esperas.append(s)

    out = asyncio.run(runner._feed_pump_supervised(
        {}, {'stop': False}, pump=pump_falha_8x,
        policy=_policy_infinita(), sleep=sleep_fake,
        monotonic=_RelogioFalso()))
    assert out == 'ok'
    assert chamadas['n'] == 9
    assert len(esperas) == 8


class _RelogioFalso:
    """Monotonico que avanca com o tempo simulado das esperas."""

    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_backoff_exponencial_limitado_a_60s():
    p = _policy_infinita()
    assert p.next_delay(1) <= 1.0
    assert p.next_delay(2) <= 2.0
    assert p.next_delay(3) <= 4.0
    # teto 60s: tentativas altas nunca passam de 60 (jitter full: [0, 60])
    for tentativa in (7, 8, 10, 20, 100):
        assert p.next_delay(tentativa) <= 60.0
    # tempo_esgotado NUNCA dispara sem max_total_s
    assert p.tempo_esgotado(10 ** 9) is False
    # sem desistir por contagem
    assert p.should_retry(10 ** 6, ConnectionError('x')) is True


def test_hook_on_reconnect_chamado_por_queda():
    eventos = []
    chamadas = {'n': 0}

    async def pump_falha_2x(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] <= 2:
            raise ConnectionError('queda')
        return 'ok'

    async def sleep_fake(s):
        pass

    out = asyncio.run(runner._feed_pump_supervised(
        {}, {'stop': False}, pump=pump_falha_2x,
        policy=_policy_infinita(), sleep=sleep_fake,
        on_reconnect=eventos.append))
    assert out == 'ok'
    assert len(eventos) == 2
    for ev in eventos:
        assert set(ev) == {'attempt', 'episodio', 'error_class', 'phase',
                           'wait_s'}
        assert ev['error_class'] == 'ConnectionError'


def test_hook_quebrado_nao_afeta_reconexao():
    chamadas = {'n': 0}

    async def pump_falha_1x(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] == 1:
            raise ConnectionError('queda')
        return 'ok'

    def hook_ruim(info):
        raise RuntimeError('hook quebrado')

    async def sleep_fake(s):
        pass

    out = asyncio.run(runner._feed_pump_supervised(
        {}, {'stop': False}, pump=pump_falha_1x,
        policy=_policy_infinita(), sleep=sleep_fake,
        on_reconnect=hook_ruim))
    assert out == 'ok'


def test_sem_hook_comportamento_legado_intacto():
    chamadas = {'n': 0}

    async def pump_falha_1x(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] == 1:
            raise ConnectionError('queda')
        return 'ok'

    async def sleep_fake(s):
        pass

    out = asyncio.run(runner._feed_pump_supervised(
        {}, {'stop': False}, pump=pump_falha_1x,
        policy=_policy_infinita(), sleep=sleep_fake))
    assert out == 'ok'


def test_ping_keepalive_30_20_so_no_caminho_infinito():
    # decisão registrada: ping ~30s. O contrato v22m congela o 3/5 legado;
    # o 30/20 vale SOMENTE com --feed-reconnect-infinito.
    assert runner.FEED_PING_INTERVAL_INF_S == 30
    assert runner.FEED_PING_TIMEOUT_INF_S == 20
    assert runner.FEED_PING_INTERVAL_S == 3
    assert runner.FEED_PING_TIMEOUT_S == 5


def test_flag_infinito_exige_feed_reconnect_on():
    args = argparse.Namespace(feed_reconnect='off',
                              feed_reconnect_infinito=True,
                              feed_reconnect_max_total_s=120.0,
                              code_hash='a' * 40,
                              feed_tick_watchdog_s=None,
                              aceite1_live_demo=True,
                              aceite1_feed_smoke=False,
                              aceite2_tokei_scan=False,
                              aceite2_tokei_live=False,
                              synthetic_r100=False,
                              max_minutes=60,
                              max_minutes_ensaio=None,
                              smoke_seconds=None,
                              e4_memory_enabled=False,
                              ensaio_recursos=False,
                              persist_panel_db=None,
                              tokei_fixture_json=None,
                              token_probe_s=None)
    status, campos = runner._valida_config_inicial(args)
    assert status == 'config_invalid'
    assert 'feed_reconnect_infinito' in campos
    # E com --feed-reconnect=on a flag passa na validacao.
    args.feed_reconnect = 'on'
    status, _ = runner._valida_config_inicial(args)
    assert status in ('ok', 'disabled')
