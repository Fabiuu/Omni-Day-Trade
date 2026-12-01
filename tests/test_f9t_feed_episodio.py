# f9t (decisão registrada, Driver 09:31; teste 5 caiu 09:24:41):
# orcamento de reconexao POR EPISODIO, trilha preservada no raise
# terminal, close_code via rcvd (IntEnum), contagem ping/pong e gap do
# ultimo tick no diag. Testes antigos INTACTOS.
# f9u (decisão registrada): o episodio so zera com estavel_s de TICKS
# observados (janela comeca no 1o tick; gap alem do watchdog recomeca;
# sem ticks nunca zera). Reset por ticks: tests/test_f9u_janela_ticks.py.
import asyncio
import types

import pytest

import scripts.aceite_1_live_demo as runner


class _Relogio:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def avanca(self, s):
        self.t += s


def _sleep_factory(clock):
    async def _sleep(s):
        clock.avanca(s)
    return _sleep


class _PumpRoteirizado:
    """Cada entrada do roteiro: ('falha', exc) ou ('saudavel', segundos)
    seguido de ('falha', exc) ou ('ok',)."""

    def __init__(self, clock, roteiro):
        self.clock = clock
        self.roteiro = list(roteiro)
        self.chamadas = 0

    def __call__(self, feeds, stop_flag, diag=None, **kwargs):
        self.chamadas += 1
        passo = self.roteiro.pop(0)

        async def _run():
            if passo[0] == 'saudavel':
                self.clock.avanca(passo[1])
                proximo = self.roteiro.pop(0)
                if proximo[0] == 'ok':
                    return
                raise proximo[1]
            if passo[0] == 'ok':
                return
            raise passo[1]
        return _run()


def _supervisa(pump, clock, diag, **kw):
    return runner._feed_pump_supervised(
        {'R_100': object()}, {'stop': False}, pump=pump,
        monotonic=clock, sleep=_sleep_factory(clock), diag=diag,
        max_attempts=3, max_total_s=120.0, **kw)


def test_sem_ticks_observados_nao_zera():
    # f9u: tempo de tentativa SEM ticks amostrados NUNCA zera o
    # episodio (fail-closed): 1000s 'saudavel' sem tick = orcamento
    # esgotado e a excecao original sobe, com a trilha preservada.
    clock = _Relogio()
    diag = {}
    pump = _PumpRoteirizado(clock, [
        ('falha', ConnectionError('queda 1')),
        ('saudavel', 1000.0),
        ('falha', ConnectionError('queda 2')),
        ('ok',),
    ])
    with pytest.raises(ConnectionError):
        asyncio.run(_supervisa(pump, clock, diag))
    trilha = diag['reconnect_attempts']
    assert [e['attempt'] for e in trilha] == [1, 2]
    assert diag['reconnect_episodio'] == 1
    # falha terminal registrada na trilha (wait_s=None, f9t)
    assert trilha[-1]['wait_s'] is None


def test_falhas_consecutivas_mantem_limite():
    clock = _Relogio()
    diag = {}
    pump = _PumpRoteirizado(clock, [
        ('falha', ConnectionError('1')),
        ('falha', ConnectionError('2')),
        ('falha', ConnectionError('3')),
        ('falha', ConnectionError('4')),
    ])
    with pytest.raises(ConnectionError):
        asyncio.run(_supervisa(pump, clock, diag))
    assert pump.chamadas == 3  # max_attempts=3: para na terceira
    # f9t item 2: a trilha SOBREVIVE ao raise terminal (o diag.clear()
    # do pump real a apagava e o JSON final do teste 5 perdeu tudo)
    assert len(diag['reconnect_attempts']) == 3
    assert diag['reconnect_attempt'] == 3
    assert diag['reconnect_episodio'] == 1
    assert [a['attempt'] for a in diag['reconnect_attempts']] == [1, 2, 3]


def test_orcamento_tempo_por_episodio():
    # backoff 1+2+4+8...: dentro de UM episodio, 120s esgotam e sobem
    clock = _Relogio()
    diag = {}
    pump = _PumpRoteirizado(clock, [('falha', ConnectionError('x'))] * 60)
    with pytest.raises(ConnectionError):
        asyncio.run(_supervisa(pump, clock, diag))
    assert diag['reconnect_attempts']  # trilha presente no estouro


def test_estavel_configuravel():
    clock = _Relogio()
    diag = {}
    # 30s saudaveis com estavel_s=60: MESMO episodio (nao zera)
    pump = _PumpRoteirizado(clock, [
        ('falha', ConnectionError('a')),
        ('saudavel', 30.0),
        ('falha', ConnectionError('b')),
        ('falha', ConnectionError('c')),
        ('falha', ConnectionError('d')),
    ])
    with pytest.raises(ConnectionError):
        asyncio.run(_supervisa(pump, clock, diag))
    assert diag['reconnect_episodio'] == 1
    assert [a['attempt'] for a in diag['reconnect_attempts']] == [1, 2, 3]


def test_close_code_intenum_via_rcvd():
    class FakeFrame:
        code = 1011
        reason = 'texto livre do servidor que NAO deve vazar'

    class FakeClosed(Exception):
        rcvd = FakeFrame()
        sent = None

    info = runner._sanitize_pump_error(FakeClosed(), phase='recv',
                                       symbol='R_100', feeds={})
    assert info['close_code'] == 1011
    assert type(info['close_code']) is int
    assert 'close_reason' not in info  # motivo livre nao vaza
    assert info['close_reason_len'] == len(FakeFrame.reason)


def test_pingpong_e_tick_gap_no_diag():
    info = runner._sanitize_pump_error(
        ValueError('x'), phase='recv', symbol='R_100', feeds={},
        pingpong=(12, 11), tick_gap_s=0.36)
    assert info['pings_enviados'] == 12
    assert info['pongs_recebidos'] == 11
    assert info['tick_gap_s'] == 0.36
    # sem os kwargs: nada novo (comportamento legado intacto)
    info2 = runner._sanitize_pump_error(ValueError('x'), phase='recv',
                                        symbol='R_100', feeds={})
    assert 'pings_enviados' not in info2
    assert 'tick_gap_s' not in info2


def test_conexao_contadora_conta_ping_e_pong():
    # a subclasse conta ping() chamados e pongs resolvidos SEM mudar o
    # contrato: ping() retorna o future de pong da biblioteca
    cls = runner._conta_pingpong_connection_class()
    from websockets.asyncio.client import ClientConnection
    assert issubclass(cls, ClientConnection)

    async def _vai():
        inst = cls.__new__(cls)
        inst.pings_enviados = 0
        inst.pongs_recebidos = 0
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        fut.set_result(0.05)
        original = ClientConnection.ping

        async def _falso(self, data=None):
            return fut
        ClientConnection.ping = _falso
        try:
            r = await inst.ping()
        finally:
            ClientConnection.ping = original
        assert r is fut
        assert inst.pings_enviados == 1
        await asyncio.sleep(0)
        assert inst.pongs_recebidos == 1

    asyncio.run(_vai())
    # wiring: o connect contador e um partial com create_connection
    conn = runner._connect_contando()
    assert 'create_connection' in conn.keywords
    assert conn.keywords['create_connection'] is cls
