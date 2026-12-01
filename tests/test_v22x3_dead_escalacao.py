"""v22x3 (decisão registrada): modo infinito com feed morto ESCALA para
restart do processo apos N s sem tick (fail-closed rc6), em vez de
ficar zumbi reconectando para sempre."""
import asyncio

import pytest

import scripts.aceite_1_live_demo as runner


class _Feed:
    def __init__(self, last_mono=None):
        self.last_mono = last_mono


def _pump_morto(exc_cls=ConnectionError):
    async def pump(feeds, stop_flag, diag=None, **kw):
        raise exc_cls('sem rede')
    return pump


@pytest.mark.asyncio
async def test_sem_tick_escala_apos_deadline():
    # v22x34 (decisão registrada): falha de REDE (ConnectionError/gaierror/
    # timeout/silencio) NUNCA mais escala - e transitoria, reconexao
    # infinita. A escalacao rc6 so resta para erro NAO-rede (bug), que
    # e o que este teste pina agora (ValueError).
    diag = {}
    clock = {'t': 1000.0}

    async def sleep(d):
        clock['t'] += d

    with pytest.raises(ValueError):
        await runner._feed_pump_supervised(
            {'frxEURUSD': _Feed()}, {'stop': False},
            pump=_pump_morto(exc_cls=ValueError),
            monotonic=lambda: clock['t'], sleep=sleep,
            diag=diag, max_total_s=None, dead_escalacao_s=100.0,
            policy=runner__policy())
    assert diag.get('feed_dead_escalacao_s') == 100.0
    assert diag['reconnect_attempts'][-1]['wait_s'] is None


def runner__policy():
    from engine.deriv.reconexao import ReconnectPolicy
    return ReconnectPolicy(base_delay=1.0, max_delay=5.0, max_attempts=0,
                           max_total_s=None)


@pytest.mark.asyncio
async def test_tick_recente_nao_escala():
    # com tick VIVO (last_mono fresco) a falha segue o fluxo normal de
    # retry - a escalacao respeita o ultimo tick, nao a largada
    diag = {}
    clock = {'t': 1000.0}
    chamadas = {'n': 0}

    async def pump(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] >= 4:
            return None  # recuperou: pump encerra normal
        raise ConnectionError('queda')

    async def sleep(d):
        clock['t'] += d

    feeds = {'frxEURUSD': _Feed(last_mono=1000.0)}

    async def mantem_tick():
        while True:
            await asyncio.sleep(0.001)
            feeds['frxEURUSD'].last_mono = clock['t']

    t = asyncio.create_task(mantem_tick())
    try:
        await runner._feed_pump_supervised(
            feeds, {'stop': False}, pump=pump,
            monotonic=lambda: clock['t'], sleep=sleep, diag=diag,
            max_total_s=None, dead_escalacao_s=100.0,
            policy=runner__policy())
    finally:
        t.cancel()
    assert 'feed_dead_escalacao_s' not in diag


@pytest.mark.asyncio
async def test_sem_flag_legado_byte_identico():
    # dead_escalacao_s=None: sem escalacao - o teto do policy manda
    clock = {'t': 1000.0}

    async def sleep(d):
        clock['t'] += d

    with pytest.raises(ConnectionError):
        await runner._feed_pump_supervised(
            {'frxEURUSD': _Feed()}, {'stop': False},
            pump=_pump_morto(), monotonic=lambda: clock['t'], sleep=sleep,
            diag={}, max_total_s=None, dead_escalacao_s=None,
            policy=runner__policy_teto())


def runner__policy_teto():
    from engine.deriv.reconexao import ReconnectPolicy
    return ReconnectPolicy(base_delay=1.0, max_delay=5.0, max_attempts=3,
                           max_total_s=10.0)


@pytest.mark.asyncio
async def test_falha_connect_pos_reset_nao_escala_com_tick_fresco():
    # v22x34 (incidente registrado): tentativa 1 com
    # ticks frescos; reset_para_reconnect zera last_mono; a tentativa 2
    # falha no connect (gaierror/DNS) 40s depois do ultimo tick. A
    # escalacao NAO pode medir "tempo sem tick" desde o boot do
    # supervisor (~25 min > 600s) - a referencia e o ultimo tick
    # OBSERVADO em qualquer tentativa.
    import socket
    diag = {}
    clock = {'t': 1000.0}

    async def sleep(d):
        clock['t'] += d

    class _FeedR:
        def __init__(self):
            self.last_mono = None

        def reset_para_reconnect(self):
            self.last_mono = None

    feeds = {'frxEURUSD': _FeedR()}
    chamadas = {'n': 0}

    async def pump(feeds_, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] == 1:
            # ~25 min de ticks saudaveis; o ultimo fica em last_mono.
            clock['t'] = 2500.0
            feeds_['frxEURUSD'].last_mono = 2500.0
            # janela real curta para o supervisor observar o tick
            await asyncio.sleep(1.2)
            raise ConnectionError('caiu')
        if chamadas['n'] == 2:
            raise socket.gaierror('dns')
        return None  # recuperou

    await runner._feed_pump_supervised(
        feeds, {'stop': False}, pump=pump,
        monotonic=lambda: clock['t'], sleep=sleep, diag=diag,
        max_total_s=None, dead_escalacao_s=600.0,
        watchdog_s=10.0, watchdog_first_s=10000.0,
        policy=runner__policy())
    assert 'feed_dead_escalacao_s' not in diag
    assert chamadas['n'] == 3


@pytest.mark.asyncio
async def test_erro_rede_nunca_escala_mesmo_sem_tick_desde_o_boot():
    # v22x34 (decisão registrada, decisão registrada
    # conexao sao TRANSITORIOS - reconexao infinita com backoff, NUNCA
    # rc6/HALT so por rede, mesmo com ZERO ticks desde o boot e o
    # relogio muito alem do dead_escalacao_s. Recuperou = retorna.
    import socket
    diag = {}
    clock = {'t': 1000.0}

    async def sleep(d):
        clock['t'] += 150.0  # cada backoff avanca 150s no relogio

    class _FeedR:
        last_mono = None

        def reset_para_reconnect(self):
            self.last_mono = None

    chamadas = {'n': 0}

    async def pump(feeds_, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] < 6:
            raise socket.gaierror('dns')
        return None  # rede voltou

    await runner._feed_pump_supervised(
        {'frxEURUSD': _FeedR()}, {'stop': False}, pump=pump,
        monotonic=lambda: clock['t'], sleep=sleep, diag=diag,
        max_total_s=None, dead_escalacao_s=600.0,
        watchdog_s=10.0, watchdog_first_s=30.0,
        policy=runner__policy())
    # 5 falhas de DNS x 150s de backoff = 750s MUITO alem dos 600s:
    # a regra velha teria escalado; a nova NUNCA escala por rede.
    assert clock['t'] > 1000.0 + 600.0
    assert chamadas['n'] == 6
    assert 'feed_dead_escalacao_s' not in diag


class _CM:
    def __init__(self, result=None, exc=None):
        self.result = result
        self.exc = exc

    async def __aenter__(self):
        if self.exc is not None:
            raise self.exc
        return self.result

    async def __aexit__(self, *a):
        return False


@pytest.mark.asyncio
async def test_ipv4_primeiro_sucesso_sem_fallback():
    # v22x34 (decisão registrada): AF_INET na 1a tentativa; sucesso = SEM
    # fallback.
    import socket
    chamadas = []

    def lib(uri, **kw):
        chamadas.append(kw.get('family'))
        return _CM(result='ws-ipv4')

    connect = runner._connect_ipv4_primeiro(lib)
    async with connect('wss://ws.derivws.com/websockets/v3',
                       ping_interval=3) as ws:
        assert ws == 'ws-ipv4'
    assert chamadas == [socket.AF_INET]


@pytest.mark.asyncio
async def test_ipv4_falha_rede_cai_no_fallback_padrao():
    # Falha de REDE (gaierror) no AF_INET: cai no caminho padrao
    # (AF_UNSPEC, IPv6 incluso).
    import socket
    chamadas = []

    def lib(uri, **kw):
        chamadas.append(kw.get('family'))
        if kw.get('family') == socket.AF_INET:
            return _CM(exc=socket.gaierror('so ipv6'))
        return _CM(result='ws-default')

    connect = runner._connect_ipv4_primeiro(lib)
    async with connect('wss://ws.derivws.com/websockets/v3') as ws:
        assert ws == 'ws-default'
    assert chamadas == [socket.AF_INET, None]


@pytest.mark.asyncio
async def test_erro_nao_rede_nao_cai_no_fallback():
    # O que NAO e rede (bug/handshake recusado) propaga SEM fallback.
    import socket
    chamadas = []

    def lib(uri, **kw):
        chamadas.append(kw.get('family'))
        return _CM(exc=ValueError('bug'))

    connect = runner._connect_ipv4_primeiro(lib)
    with pytest.raises(ValueError):
        async with connect('wss://ws.derivws.com/websockets/v3'):
            pass
    assert chamadas == [socket.AF_INET]


def test_wiring_ipv4_primeiro_no_connect_contador():
    # O caminho --feed-reconnect on recebe o wrapper sobre o connect
    # contador de ping/pong (que segue partial com create_connection).
    conn = runner._connect_contando()
    assert 'create_connection' in conn.keywords
    wrap = runner._connect_ipv4_primeiro(conn)
    cm = wrap('wss://ws.derivws.com/websockets/v3')
    assert isinstance(cm, runner._ConnectIPv4Primeiro)
    assert cm._connect_lib is conn
