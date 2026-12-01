# f9u (Driver revisao f9t com reproducao; decisão registrada): a janela de
# estabilidade comeca no 1o TICK apos a (re)conexao e qualquer gap de
# tick alem do limite do watchdog ZERA a contagem. Tempo real com
# parametros pequenos (padrao dos testes de watchdog do v22m2f3).
import asyncio
import time
import types

import pytest

import scripts.aceite_1_live_demo as runner

ESTAVEL = 2.5
WATCHDOG = 2.0


class _FeedFalso:
    def __init__(self):
        self.last_mono = None

    def reset_para_reconnect(self):
        self.last_mono = None


def _policy():
    from engine.deriv.reconexao import ReconnectPolicy
    return ReconnectPolicy(base_delay=0.01, max_delay=0.02,
                           max_attempts=5, max_total_s=120.0)


class _Pump:
    """Roteiro por chamada: ('connect', s) sem ticks; ('ticks', s, dt);
    ('silencio', s); ('falha',); ('ok',)."""

    def __init__(self, roteiros):
        self.roteiros = [list(r) for r in roteiros]
        self.chamadas = 0

    def __call__(self, feeds, stop_flag, diag=None, **kw):
        roteiro = self.roteiros[min(self.chamadas, len(self.roteiros) - 1)]
        self.chamadas += 1
        feed = list(feeds.values())[0]

        async def _run():
            for passo in roteiro:
                if passo[0] == 'connect':
                    await asyncio.sleep(passo[1])
                elif passo[0] == 'ticks':
                    fim = time.monotonic() + passo[1]
                    while time.monotonic() < fim:
                        feed.last_mono = time.monotonic()
                        await asyncio.sleep(passo[2])
                elif passo[0] == 'silencio':
                    await asyncio.sleep(passo[1])
                elif passo[0] == 'falha':
                    raise ConnectionError('fechou')
                elif passo[0] == 'ok':
                    return 'ok'
            return 'ok'
        return _run()


def _supervisa(pump, diag):
    feed = _FeedFalso()
    return runner._feed_pump_supervised(
        {'R_100': feed}, {'stop': False}, pump=pump, policy=_policy(),
        diag=diag, watchdog_s=WATCHDOG, watchdog_first_s=5.0,
        estavel_s=ESTAVEL)


def test_conexao_25_ticks_35_NAO_zera():
    # Cenario do Driver (escala 1:100): 25s ate o 1o tick + 35s de
    # ticks a cada 2s e fecha -> so 35s saudaveis < 60: NAO zera.
    diag = {}
    pump = _Pump([
        [('falha',)],
        [('connect', 0.25), ('ticks', 1.2, 0.02), ('falha',)],
        [('ok',)],
    ])
    out = asyncio.run(_supervisa(pump, diag))
    assert out == 'ok'
    assert pump.chamadas == 3
    assert diag['reconnect_episodio'] == 1
    assert [a['attempt'] for a in diag['reconnect_attempts']] == [1, 2]


def test_60s_de_ticks_continuos_zera():
    diag = {}
    pump = _Pump([
        [('falha',)],
        [('connect', 0.25), ('ticks', 4.2, 0.02), ('falha',)],
        [('ok',)],
    ])
    out = asyncio.run(_supervisa(pump, diag))
    assert out == 'ok'
    assert diag['reconnect_episodio'] == 2
    # episodio novo: a 2a falha conta como attempt 1 do novo episodio
    assert [a['attempt'] for a in diag['reconnect_attempts']] == [1, 1]


def test_30_ticks_gap_30_NAO_zera():
    # decisão registrada: 30s de ticks + gap + 30s de ticks = NAO zera (o
    # gap alem do watchdog derruba a tentativa; os 30s seguintes nao
    # completam a janela de 60).
    diag = {}
    pump = _Pump([
        [('falha',)],
        [('ticks', 1.2, 0.02), ('silencio', 3.0)],   # watchdog mata
        [('connect', 0.05), ('ticks', 1.2, 0.02), ('falha',)],
        [('ok',)],
    ])
    out = asyncio.run(_supervisa(pump, diag))
    assert out == 'ok'
    assert diag['reconnect_episodio'] == 1
    erros = [a['error_class'] for a in diag['reconnect_attempts']]
    assert erros[1] == '_FeedTickSilence'
    assert [a['attempt'] for a in diag['reconnect_attempts']] == [1, 2, 3]


def test_f9x_silencio_apos_janela_retenta_com_orcamento_cheio():
    # f9x (decisão registrada; cenario do teste 5 f9u, 11:33:38): cai ->
    # reconecta -> janela saudavel LONGA (>= estavel) -> silencio de
    # ticks -> a retentativa acontece com o ORCAMENTO CHEIO, porque o
    # reset e PROATIVO (a cada tick, com evento episode_reset). Sem o
    # f9x o silencio herdava o relogio da 1a falha: max_total_s=2.0
    # esgotaria (~6s decorridos) e o runner cairia (rc6).
    from engine.deriv.reconexao import ReconnectPolicy
    diag = {}
    pump = _Pump([
        [('falha',)],
        [('connect', 0.05), ('ticks', 4.2, 0.02), ('silencio', 3.5)],
        [('ok',)],
    ])
    policy = ReconnectPolicy(base_delay=0.01, max_delay=0.02,
                             max_attempts=5, max_total_s=2.0)
    feed = _FeedFalso()
    out = asyncio.run(runner._feed_pump_supervised(
        {'R_100': feed}, {'stop': False}, pump=pump, policy=policy,
        diag=diag, watchdog_s=WATCHDOG, watchdog_first_s=5.0,
        estavel_s=ESTAVEL))
    assert out == 'ok'
    assert pump.chamadas == 3
    assert diag['reconnect_episodio'] == 2
    resets = diag['episode_resets']
    assert len(resets) == 1
    assert resets[0]['evento'] == 'episode_reset'
    assert resets[0]['episodio'] == 1
    assert resets[0]['tentativas_zeradas'] == 1
    assert resets[0]['janela_ticks_s'] >= ESTAVEL
    erros = [a['error_class'] for a in diag['reconnect_attempts']]
    assert erros == ['ConnectionError', '_FeedTickSilence']
    assert [a['attempt'] for a in diag['reconnect_attempts']] == [1, 1]


def test_f9x_sem_ticks_nunca_reseta():
    # fail-closed mantido: sem watchdog (sem amostragem) ou sem janela
    # fechada de ticks, o orcamento NUNCA zera.
    from engine.deriv.reconexao import ReconnectPolicy
    diag = {}
    pump = _Pump([
        [('falha',)],
        [('connect', 0.05), ('ticks', 4.2, 0.02), ('falha',)],
        [('ok',)],
    ])
    policy = ReconnectPolicy(base_delay=0.01, max_delay=0.02,
                             max_attempts=5, max_total_s=120.0)
    feed = _FeedFalso()
    out = asyncio.run(runner._feed_pump_supervised(
        {'R_100': feed}, {'stop': False}, pump=pump, policy=policy,
        diag=diag, watchdog_s=None, estavel_s=ESTAVEL))
    assert out == 'ok'
    assert diag['reconnect_episodio'] == 1
    assert diag['episode_resets'] == []
    assert [a['attempt'] for a in diag['reconnect_attempts']] == [1, 2]
