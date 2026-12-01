# v22m (decisão registrada, spec 18:17): supervisor de reconexao em
# processo do feed publico + keepalive aditivo no pump. Testes NOVOS;
# pump de uma tentativa (_feed_pump) segue pinado e intacto.
import asyncio

import pytest

from engine.deriv.reconexao import ReconnectPolicy

import scripts.aceite_1_live_demo as runner


def _policy_deterministica(max_attempts=3):
    return ReconnectPolicy(base_delay=1.0, max_delay=4.0,
                           max_attempts=max_attempts, jitter='none')


def test_supervisor_retenta_e_reconecta():
    chamadas = {'n': 0}

    async def pump_falha_uma_vez(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] == 1:
            raise ConnectionError('queda')
        return 'ok'

    esperas = []

    async def sleep_fake(s):
        esperas.append(s)

    out = asyncio.run(runner._feed_pump_supervised(
        {}, {'stop': False}, pump=pump_falha_uma_vez,
        policy=_policy_deterministica(), sleep=sleep_fake))
    assert out == 'ok'
    assert chamadas['n'] == 2
    assert esperas == [1.0]


def test_supervisor_esgota_e_sobe_excecao_original():
    async def pump_sempre_falha(feeds, stop_flag, diag=None, **kw):
        raise ConnectionError('sempre')

    esperas = []

    async def sleep_fake(s):
        esperas.append(s)

    with pytest.raises(ConnectionError):
        asyncio.run(runner._feed_pump_supervised(
            {}, {'stop': False}, pump=pump_sempre_falha,
            policy=_policy_deterministica(), sleep=sleep_fake))
    # 3 tentativas, 2 backoffs deterministicos (1s, 2s)
    assert esperas == [1.0, 2.0]


def test_supervisor_nunca_retenta_cancelamento():
    chamadas = {'n': 0}

    async def pump_cancela(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(runner._feed_pump_supervised(
            {}, {'stop': False}, pump=pump_cancela,
            policy=_policy_deterministica(),
            sleep=lambda s: asyncio.sleep(0)))
    assert chamadas['n'] == 1


def test_supervisor_nunca_retenta_erro_empacotado_em_cancel():
    # CleanupErrorUnderCancel: Exception cuja causa e CancelledError —
    # retentar consumiria o cancel e travaria o shutdown.
    chamadas = {'n': 0}

    async def pump_cleanup_falho(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        try:
            raise asyncio.CancelledError()
        except asyncio.CancelledError as c:
            raise RuntimeError('cleanup falhou') from c

    with pytest.raises(RuntimeError):
        asyncio.run(runner._feed_pump_supervised(
            {}, {'stop': False}, pump=pump_cleanup_falho,
            policy=_policy_deterministica(),
            sleep=lambda s: asyncio.sleep(0)))
    assert chamadas['n'] == 1


def test_pump_passa_keepalive_ao_connect():
    visto = {}

    def connect_fake(url, **kw):
        visto.update(kw)
        raise OSError('fora do ar')

    with pytest.raises(OSError):
        asyncio.run(runner._feed_pump(
            {}, {'stop': False}, connect=connect_fake,
            ping_interval=3, ping_timeout=5))
    assert visto['ping_interval'] == 3
    assert visto['ping_timeout'] == 5


def test_pump_sem_kwargs_mantem_legado_none():
    visto = {}

    def connect_fake(url, **kw):
        visto.update(kw)
        raise OSError('fora do ar')

    with pytest.raises(OSError):
        asyncio.run(runner._feed_pump(
            {}, {'stop': False}, connect=connect_fake))
    assert visto['ping_interval'] is None
    assert visto['ping_timeout'] is None


# ---- 2/2: sessao privada (reconnect+reauth) e gate pos-reconnect ----
import json
import sqlite3


class _SessionFake:
    def __init__(self, falhas=0):
        self.falhas = falhas
        self.connects = 0
        self.portfolio = []
        self.poc = {}
        self.poc_calls = []

    async def connect_and_verify(self):
        self.connects += 1
        if self.connects <= self.falhas:
            raise ConnectionError('broker fora')

    async def _portfolio_message(self):
        return json.dumps({'portfolio': {
            'contracts': [{'contract_id': c} for c in self.portfolio]}}), 1

    async def _proposal_open_contract_message(self, contract_id):
        self.poc_calls.append(contract_id)
        return json.dumps({'proposal_open_contract':
                           self.poc.get(contract_id, {'status': 'open'})}), 2


def _db(em_voo=()):
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE order_intents('
                 'idempotency_key TEXT, scope TEXT, decision_id INTEGER,'
                 ' proposal_id INTEGER, created_ms INTEGER,'
                 ' contract_id INTEGER, state TEXT)')
    for cid in em_voo:
        conn.execute('INSERT INTO order_intents VALUES(?,?,?,?,?,?,?)',
                     ('k%s' % cid, 'sc', 1, 10, 1000, cid,
                      'bought_unrecorded'))
    return conn


def test_session_reconnect_retenta_e_reautentica():
    sess = _SessionFake(falhas=1)
    esperas = []

    async def sleep_fake(s):
        esperas.append(s)

    asyncio.run(runner._session_reconnect(
        sess, policy=_policy_deterministica(), sleep=sleep_fake))
    assert sess.connects == 2
    assert esperas == [1.0]


def test_session_reconnect_esgota_e_sobe_excecao():
    sess = _SessionFake(falhas=99)
    with pytest.raises(ConnectionError):
        asyncio.run(runner._session_reconnect(
            sess, policy=_policy_deterministica(),
            sleep=lambda s: asyncio.sleep(0)))
    assert sess.connects == 3


def test_gate_ok_sem_em_voo_e_broker_vazio():
    sess = _SessionFake()
    out = asyncio.run(runner._post_reconnect_gate(_db(), sess))
    assert out == 'ok'
    assert sess.poc_calls == []  # POC so com em voo


def test_gate_diverge_com_contrato_desconhecido_no_broker():
    sess = _SessionFake()
    sess.portfolio = [777]  # broker tem contrato que a memoria nao conhece
    out = asyncio.run(runner._post_reconnect_gate(_db(), sess))
    assert out == 'diverged'
    assert sess.poc_calls == []


def test_gate_ok_com_em_voo_aberto_nas_duas_pontas():
    sess = _SessionFake()
    sess.portfolio = [555]
    # Driver v22m (aceite 18:52): POC so vale com contract_id batendo
    # e status/is_sold contando a mesma historia (open + 0).
    sess.poc[555] = {'contract_id': 555, 'status': 'open', 'is_sold': 0}
    out = asyncio.run(runner._post_reconnect_gate(_db(em_voo=(555,)), sess))
    assert out == 'ok'
    assert sess.poc_calls == [555]


def test_gate_diverge_com_em_voo_vendido_no_broker():
    sess = _SessionFake()
    sess.portfolio = [555]
    sess.poc[555] = {'contract_id': 555, 'status': 'sold', 'is_sold': 1}
    out = asyncio.run(runner._post_reconnect_gate(_db(em_voo=(555,)), sess))
    assert out == 'diverged'


def test_gate_diverge_quando_broker_esquece_contrato_da_memoria():
    # Driver v22m (test_04 missing): contrato local AUSENTE do
    # portfolio do broker = divergencia, nunca 'ok'.
    sess = _SessionFake()
    sess.portfolio = []
    out = asyncio.run(runner._post_reconnect_gate(_db(em_voo=(555,)), sess))
    assert out == 'diverged'
    assert sess.poc_calls == []


def test_gate_diverge_com_poc_de_outro_contrato():
    # Driver v22m (test_04 wrong_poc_id).
    sess = _SessionFake()
    sess.portfolio = [555]
    sess.poc[555] = {'contract_id': 999, 'status': 'open', 'is_sold': 0}
    out = asyncio.run(runner._post_reconnect_gate(_db(em_voo=(555,)), sess))
    assert out == 'diverged'


def test_gate_diverge_com_status_contraditorio():
    # Driver v22m (test_04 contradictory): sold + is_sold 0.
    sess = _SessionFake()
    sess.portfolio = [555]
    sess.poc[555] = {'contract_id': 555, 'status': 'sold', 'is_sold': 0}
    out = asyncio.run(runner._post_reconnect_gate(_db(em_voo=(555,)), sess))
    assert out == 'diverged'


def test_gate_failed_com_portfolio_malformado():
    # Driver v22m (test_04 malformed_portfolio): contrato sem
    # contract_id inteiro NUNCA vira 'portfolio vazio'.
    sess = _SessionFake()
    sess.portfolio = ['not-an-integer']
    out = asyncio.run(runner._post_reconnect_gate(_db(em_voo=(555,)), sess))
    assert out == 'failed'


def test_gate_failed_quando_consulta_falha():
    class _SessQuebrada(_SessionFake):
        async def _portfolio_message(self):
            raise RuntimeError('ws morto')

    out = asyncio.run(runner._post_reconnect_gate(_db(), _SessQuebrada()))
    assert out == 'failed'


def _db_com_estado(state, contract_id=None):
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE order_intents('
                 'idempotency_key TEXT, scope TEXT, decision_id INTEGER,'
                 ' proposal_id INTEGER, created_ms INTEGER,'
                 ' contract_id INTEGER, state TEXT)')
    conn.execute('INSERT INTO order_intents VALUES(?,?,?,?,?,?,?)',
                 ('k1', 'sc', 1, 10, 1000, contract_id, state))
    return conn


def test_gate_bloqueia_intent_unknown_sem_contract_id():
    # Alerta do registro: unknown sem contract_id NUNCA pode ser
    # lido como 'portfolio vazio = sem ordem' — segue BLOQUEADO.
    sess = _SessionFake()  # broker vazio
    out = asyncio.run(runner._post_reconnect_gate(
        _db_com_estado('unknown'), sess))
    assert out == 'diverged'


def test_gate_bloqueia_intent_uncertain():
    sess = _SessionFake()
    out = asyncio.run(runner._post_reconnect_gate(
        _db_com_estado('uncertain'), sess))
    assert out == 'diverged'


def test_gate_bloqueia_bought_unrecorded_sem_contract_id():
    sess = _SessionFake()
    out = asyncio.run(runner._post_reconnect_gate(
        _db_com_estado('bought_unrecorded', contract_id=None), sess))
    assert out == 'diverged'
    assert sess.poc_calls == []


def test_gate_intent_reservado_sem_frame_nao_bloqueia():
    # Intents 'intent' (reservados) expiram sem ordem (frescor <2s da
    # reserva): nao ha exposicao, gate segue para o portfolio.
    sess = _SessionFake()
    out = asyncio.run(runner._post_reconnect_gate(
        _db_com_estado('intent'), sess))
    assert out == 'ok'
