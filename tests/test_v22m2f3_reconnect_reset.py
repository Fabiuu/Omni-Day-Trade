"""v22m2f3 (decisão registrada): reconnect em processo com estado
de conexao resetado, watchdog de tick e trilha de diag por tentativa.

Causa raiz do exit 6 da (a) 22:45:09: conexao nova recebe subscription
id NOVA da Deriv; o feed reutilizado derrubava a tentativa 2 com
subscription_changed e as seguintes ja morriam no schedule (active()
fail-closed), ate a exaustao dos 120s.
"""
import asyncio
import json
from datetime import datetime, timezone

import pytest

import scripts.aceite_1_live_demo as runner
from engine.data.current_public_stream import StreamStopped
from engine.data.forex_public_feed import ForexPublicFeed, PAIRS
from engine.deriv.reconexao import ReconnectPolicy

NOW = 1700000040


def _tick(f, epoch=NOW, sub='fixture'):
    return dict(msg_type='tick', req_id=2, echo_req=f.requests()[1],
                subscription=dict(id=sub),
                tick=dict(symbol=f.config.symbol, epoch=epoch, quote=1.2))


def _seed(f, now=NOW, mono=100.0, sub='fixture'):
    f.ingest_tick(json.dumps(_tick(f, now, sub)), received_epoch=now,
                  monotonic_now=mono)


def test_reset_para_reconnect_limpa_estado_de_conexao():
    f = ForexPublicFeed(PAIRS[0])
    _seed(f)
    assert f.subscription_id == 'fixture' and f.frames == 1
    # Conexao nova = subscription id nova: sem reset, fail-closed.
    with pytest.raises(StreamStopped):
        _seed(f, sub='nova-id-da-deriv')
    f.reset_para_reconnect()
    assert f.subscription_id is None and f.stopped_reason is None
    assert f.frames == 0 and f.bytes == 0 and f.last_mono is None
    # Depois do reset, a id nova e aceita (resubscribe legitimo;
    # epoch novo — o deque de ticks sobrevive e deduplica por epoch).
    _seed(f, now=NOW + 2, mono=102.0, sub='nova-id-da-deriv')
    assert f.subscription_id == 'nova-id-da-deriv'


def test_last_frame_registra_resumo_sem_payload():
    f = ForexPublicFeed(PAIRS[0])
    _seed(f)
    assert f.last_frame['msg_type'] == 'tick'
    assert f.last_frame['symbol'] == PAIRS[0]
    # Frame de erro da Deriv: para fail-closed, mas o resumo fica.
    bad = _tick(f)
    bad['error'] = {'code': 'RateLimit', 'message': 'x'}
    with pytest.raises(StreamStopped):
        f.ingest_tick(json.dumps(bad), received_epoch=NOW,
                      monotonic_now=101.0)
    assert f.last_frame['error_code'] == 'RateLimit'
    assert 'message' not in f.last_frame


def _policy(max_total_s=None):
    return ReconnectPolicy(base_delay=0.01, max_delay=0.02,
                           max_attempts=0, max_total_s=max_total_s)


def test_supervised_reseta_feed_entre_tentativas():
    f = ForexPublicFeed(PAIRS[0])
    chamadas = []
    diag = {}

    async def pump(feeds, stop_flag, diag=None, **kw):
        chamadas.append(1)
        if len(chamadas) == 1:
            _seed(feeds[PAIRS[0]])
            raise ConnectionError('queda')
        # Tentativa 2: o estado de conexao foi limpo pelo supervised.
        assert feeds[PAIRS[0]].subscription_id is None
        assert feeds[PAIRS[0]].stopped_reason is None
        return 'ok'

    out = asyncio.run(runner._feed_pump_supervised(
        {PAIRS[0]: f}, {'stop': False}, pump=pump, policy=_policy(),
        diag=diag))
    assert out == 'ok' and len(chamadas) == 2
    assert len(diag['reconnect_attempts']) == 1
    assert diag['reconnect_attempts'][0]['error_class'] == 'ConnectionError'


def test_subscription_changed_no_schedule_recupera_em_processo():
    """decisão registrada: subscription_changed/StreamStopped no schedule e
    evento RECUPERAVEL — o feed volta sem sair do processo."""
    f = ForexPublicFeed(PAIRS[0])
    chamadas = []
    diag = {}

    async def pump(feeds, stop_flag, diag=None, **kw):
        chamadas.append(1)
        if len(chamadas) == 1:
            _seed(feeds[PAIRS[0]])
            feeds[PAIRS[0]].stop('subscription_changed')
        assert feeds[PAIRS[0]].stopped_reason is None  # resetado
        _seed(feeds[PAIRS[0]], now=NOW + 2, mono=102.0, sub='id-nova')
        return 'recuperado'

    out = asyncio.run(runner._feed_pump_supervised(
        {PAIRS[0]: f}, {'stop': False}, pump=pump, policy=_policy(),
        diag=diag))
    assert out == 'recuperado' and len(chamadas) == 2
    assert diag['reconnect_attempts'][0]['error_class'] == 'StreamStopped'


def test_watchdog_tick_silence_dispara_e_reconecta():
    """decisão registrada: sem tick por ~watchdog_s com conexao de pe, a
    tentativa cai para o reconnect (mesmo backoff)."""
    f = ForexPublicFeed(PAIRS[0])
    chamadas = []
    diag = {}

    async def pump(feeds, stop_flag, diag=None, **kw):
        chamadas.append(1)
        if len(chamadas) == 1:
            _seed(feeds[PAIRS[0]])  # tica uma vez e cala para sempre
            await asyncio.sleep(30)
            return 'nunca'
        return 'volta'

    out = asyncio.run(runner._feed_pump_supervised(
        {PAIRS[0]: f}, {'stop': False}, pump=pump, policy=_policy(),
        diag=diag, watchdog_s=0.2))
    assert out == 'volta'
    assert diag['reconnect_attempts'][0]['error_class'] == '_FeedTickSilence'


def test_watchdog_suspenso_em_pausa_proposital():
    """Stop pedido (pausa entre ciclos): o pump encerra sozinho, o
    watchdog NUNCA dispara."""
    f = ForexPublicFeed(PAIRS[0])
    stop = {'stop': False}

    async def pump(feeds, stop_flag, diag=None, **kw):
        _seed(feeds[PAIRS[0]])
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)
        return 'parada-limpa'

    async def cenario():
        async def para_depois():
            await asyncio.sleep(0.3)
            stop['stop'] = True
        t = asyncio.ensure_future(para_depois())
        out = await runner._feed_pump_supervised(
            {PAIRS[0]: f}, stop, pump=pump, policy=_policy(),
            diag={}, watchdog_s=0.1)
        await t
        return out

    assert asyncio.run(cenario()) == 'parada-limpa'


def test_exaustao_por_tempo_sobe_streamstopped_original():
    """Contrato pinado mantido: exit 6 (excecao original) SO apos a
    exaustao do tempo total — nunca direto."""
    f = ForexPublicFeed(PAIRS[0])
    chamadas = []
    diag = {}

    async def pump(feeds, stop_flag, diag=None, **kw):
        chamadas.append(1)
        _seed(feeds[PAIRS[0]])
        feeds[PAIRS[0]].stop('subscription_changed')

    with pytest.raises(StreamStopped):
        asyncio.run(runner._feed_pump_supervised(
            {PAIRS[0]: f}, {'stop': False}, pump=pump,
            policy=_policy(max_total_s=0.15), diag=diag))
    assert len(chamadas) >= 3  # varias tentativas dentro dos 0.15s
    assert len(diag['reconnect_attempts']) >= 2


def test_trilha_sobrevive_ao_diag_clear_do_pump():
    """Driver: o diag.clear() do _feed_pump apagava reconnect_attempts;
    agora a trilha e LOCAL e sofre rebind a cada append."""
    f = ForexPublicFeed(PAIRS[0])
    chamadas = []
    diag = {}

    async def pump(feeds, stop_flag, diag=None, **kw):
        chamadas.append(1)
        if len(chamadas) <= 2:
            if diag is not None:
                diag.clear()
                diag.update(exception='ConnectionError', phase='recv')
            raise ConnectionError('queda')
        return 'ok'

    out = asyncio.run(runner._feed_pump_supervised(
        {PAIRS[0]: f}, {'stop': False}, pump=pump, policy=_policy(),
        diag=diag))
    assert out == 'ok'
    assert [a['attempt'] for a in diag['reconnect_attempts']] == [1, 2]
    for a in diag['reconnect_attempts']:
        assert set(a) == {'attempt', 'elapsed_s', 'error_class', 'phase',
                          'wait_s'}
