"""Issue 241: roteamento de respostas WS por req_id na sessao DEMO.

Leitor dedicado + mapa req_id -> pendente: leituras em voo ao mesmo
tempo, respostas fora de ordem entregues ao dono, frame sem pendente
fail-closed, pendentes em voo derrubados em stop/close/reconexao e
recibo do buy pelo req_id exato. Transacao de compra (issue 240)
segue exclusiva contra leituras. Tudo offline, socket falso em fila.
"""
import asyncio
import json
from types import SimpleNamespace

import pytest

from engine.data.deriv_demo_readonly import DemoReadOnlySession, DemoReadOnlyError

PIN = 'DOT_FIXTURE'


class Response:
    def __init__(self, raw):
        self.raw, self.status_code = raw, 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def aiter_bytes(self):
        yield self.raw


class Socket:
    """Socket falso: send registra, recv consome a fila na ordem que o
    teste empurra (permite resposta fora de ordem e frame estranho)."""

    def __init__(self, owner):
        self.owner = owner
        self.state = SimpleNamespace(name='OPEN')
        self.sent = []
        self.frames = asyncio.Queue()

    async def send(self, raw):
        self.sent.append(json.loads(raw))

    async def recv(self):
        item = await self.frames.get()
        if isinstance(item, BaseException):
            raise item
        return item


class Harness:
    def __init__(self):
        self.sockets = []
        self.closed = 0
        self.logs = []
        self.accounts = {'data': [dict(account_id=PIN, account_type='demo',
                                        currency='USD', status='active')]}
        self.url = ('wss://api.derivws.com/trading/v1/options/ws/demo'
                    '?otp=fixture-otp')

    async def token(self):
        return 'pat_' + 'a' * 64

    def http(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    def stream(self, method, url, headers):
        data = self.accounts if method == 'GET' else {'data': {'url': self.url}}
        return Response(json.dumps(data).encode())

    def socket(self, url):
        owner = self

        class Context:
            async def __aenter__(self):
                ws = Socket(owner)
                owner.sockets.append(ws)
                self.ws = ws
                return ws

            async def __aexit__(self, *a):
                owner.closed += 1
                if hasattr(self, 'ws'):
                    self.ws.state.name = 'CLOSED'

        return Context()

    def adapter(self):
        return DemoReadOnlySession(token_provider=self.token, account_pin=PIN,
                                   log=self.logs.append,
                                   http_factory=self.http,
                                   socket_factory=self.socket)


def reply(req, value=None):
    kind = next(k for k in ('balance', 'proposal', 'proposal_open_contract',
                            'portfolio', 'time', 'profit_table') if k in req)
    if value is None:
        value = {'balance': {'balance': 10000, 'currency': 'USD'},
                 'proposal': {'id': 'fixture-proposal', 'ask_price': 1,
                              'payout': 1.85},
                 'time': 123456}.get(kind, {})
    return json.dumps(dict(req_id=req['req_id'], msg_type=kind,
                           echo_req=req, **{kind: value}))


async def wait_sent(ws, n):
    for _ in range(1000):
        if len(ws.sent) >= n:
            return
        await asyncio.sleep(0)
    raise AssertionError(f'sent={ws.sent!r}')


@pytest.mark.asyncio
async def test_leituras_concorrentes_respostas_fora_de_ordem():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    try:
        ws = h.sockets[0]
        tarefas = [asyncio.ensure_future(s.balance()),
                   asyncio.ensure_future(s._portfolio_message()),
                   asyncio.ensure_future(s._time_message())]
        await wait_sent(ws, 3)
        # Respostas na ordem inversa do envio: cada uma vai ao dono.
        for req in reversed(ws.sent):
            ws.frames.put_nowait(reply(req))
        saldo, (raw_port, rid_port), (raw_time, rid_time) = \
            await asyncio.wait_for(asyncio.gather(*tarefas), 5)
        assert saldo['balance'] == '10000'
        assert json.loads(raw_port)['msg_type'] == 'portfolio'
        assert json.loads(raw_time)['time'] == 123456
        assert {rid_port, rid_time} == {2, 3}
        assert h.closed == 0
    finally:
        await s.close()


@pytest.mark.asyncio
async def test_quote_e_poc_concorrentes_fora_de_ordem():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    try:
        ws = h.sockets[0]
        quote = asyncio.ensure_future(
            s.proposal(symbol='frxEURUSD', direction='CALL'))
        poc = asyncio.ensure_future(s._proposal_open_contract_message(123))
        await wait_sent(ws, 2)
        for req in reversed(ws.sent):
            ws.frames.put_nowait(reply(req))
        resultado, (raw_poc, _) = await asyncio.wait_for(
            asyncio.gather(quote, poc), 5)
        assert resultado['ask_price'] == '1'
        assert json.loads(raw_poc)['msg_type'] == 'proposal_open_contract'
    finally:
        await s.close()


@pytest.mark.asyncio
async def test_profit_table_e_balance_concorrentes():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    try:
        ws = h.sockets[0]
        profit = asyncio.ensure_future(s._profit_table_message(date_from=1000))
        saldo = asyncio.ensure_future(s.balance())
        await wait_sent(ws, 2)
        for req in reversed(ws.sent):
            ws.frames.put_nowait(reply(req))
        (raw_profit, _), resultado = await asyncio.wait_for(
            asyncio.gather(profit, saldo), 5)
        assert json.loads(raw_profit)['msg_type'] == 'profit_table'
        assert resultado['balance'] == '10000'
        enviado = next(r for r in ws.sent if 'profit_table' in r)
        assert enviado['date_from'] == 1000 and enviado['limit'] == 500
    finally:
        await s.close()


@pytest.mark.asyncio
async def test_frame_sem_pendente_fail_closed():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    ws = h.sockets[0]
    tarefa = asyncio.ensure_future(s.balance())
    await wait_sent(ws, 1)
    ws.frames.put_nowait(json.dumps(
        dict(req_id=999, msg_type='balance',
             balance={'balance': 1, 'currency': 'USD'})))
    with pytest.raises(DemoReadOnlyError) as erro:
        await asyncio.wait_for(tarefa, 5)
    assert erro.value.requisito == 'WS_CORRELATION'
    assert h.closed == 1
    with pytest.raises(DemoReadOnlyError):
        await s.balance()
    await s.close()


@pytest.mark.asyncio
async def test_frame_duplicado_fail_closed_na_proxima_operacao():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    ws = h.sockets[0]
    tarefa = asyncio.ensure_future(s.balance())
    await wait_sent(ws, 1)
    duplicado = reply(ws.sent[0])
    ws.frames.put_nowait(duplicado)
    assert (await asyncio.wait_for(tarefa, 5))['balance'] == '10000'
    # Duplicado atrasado fica no buffer; a proxima operacao o encontra
    # sem pendente e a sessao aborta fail-closed, sem entregar o frame
    # velho como resposta do portfolio.
    ws.frames.put_nowait(duplicado)
    with pytest.raises(DemoReadOnlyError) as erro:
        await asyncio.wait_for(s._portfolio_message(), 5)
    assert erro.value.requisito == 'WS_CORRELATION'
    assert h.closed == 1
    await s.close()


@pytest.mark.asyncio
async def test_recibo_buy_por_req_id_com_leitura_em_voo():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    try:
        ws = h.sockets[0]
        poc = asyncio.ensure_future(s._proposal_open_contract_message(123))
        recibo = asyncio.ensure_future(
            s._await_incoming_message(timeout_s=5, req_id=424242))
        await wait_sent(ws, 1)
        # Frame do buy chega antes da resposta do POC: vai ao recibo.
        ws.frames.put_nowait(json.dumps(
            dict(req_id=424242, msg_type='buy', buy={'contract_id': 7})))
        ws.frames.put_nowait(reply(ws.sent[0]))
        raw, (raw_poc, _) = await asyncio.wait_for(
            asyncio.gather(recibo, poc), 5)
        assert json.loads(raw)['buy']['contract_id'] == 7
        assert json.loads(raw_poc)['msg_type'] == 'proposal_open_contract'
    finally:
        await s.close()


@pytest.mark.asyncio
async def test_erro_buy_por_req_id_preserva_codigo():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    ws = h.sockets[0]
    recibo = asyncio.ensure_future(
        s._await_incoming_message(timeout_s=5, req_id=424242))
    await asyncio.sleep(0)
    ws.frames.put_nowait(json.dumps(
        dict(req_id=424242, msg_type='buy',
             error={'code': 'ContractBuyValidationError',
                    'message': 'fixture'})))
    with pytest.raises(DemoReadOnlyError) as erro:
        await asyncio.wait_for(recibo, 5)
    assert erro.value.classe == 'ErroApi'
    assert erro.value.codigo == 'ContractBuyValidationError'
    await s.close()


@pytest.mark.asyncio
async def test_transacao_compra_exclui_leitura_issue240():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    try:
        ws = h.sockets[0]
        async with s.transacao_compra():
            leitura = asyncio.ensure_future(s.balance())
            await asyncio.sleep(0.05)
            assert ws.sent == []  # leitura nao entra no meio da compra
            assert not leitura.done()
        await wait_sent(ws, 1)
        ws.frames.put_nowait(reply(ws.sent[0]))
        assert (await asyncio.wait_for(leitura, 5))['balance'] == '10000'
    finally:
        await s.close()


@pytest.mark.asyncio
async def test_stop_derruba_pendentes_em_voo():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    ws = h.sockets[0]
    tarefas = [asyncio.ensure_future(s.balance()),
               asyncio.ensure_future(s._time_message())]
    await wait_sent(ws, 2)
    s.stop()
    for tarefa in tarefas:
        with pytest.raises(DemoReadOnlyError):
            await asyncio.wait_for(tarefa, 5)
    await s.close()


@pytest.mark.asyncio
async def test_close_derruba_pendente_e_reconexao_limpa():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    ws = h.sockets[0]
    tarefa = asyncio.ensure_future(s.balance())
    await wait_sent(ws, 1)
    fechamento = asyncio.ensure_future(s.close())
    with pytest.raises(DemoReadOnlyError):
        await asyncio.wait_for(tarefa, 5)
    await asyncio.wait_for(fechamento, 5)
    assert h.closed == 1
    # Reconexao: pendente/frame da geracao antiga nao vaza; req_id
    # recomeca e a resposta nova vai ao dono novo.
    await s.connect_and_verify()
    ws2 = h.sockets[1]
    tarefa2 = asyncio.ensure_future(s.balance())
    await wait_sent(ws2, 1)
    assert ws2.sent[0]['req_id'] == 1
    ws2.frames.put_nowait(reply(ws2.sent[0]))
    assert (await asyncio.wait_for(tarefa2, 5))['balance'] == '10000'
    await s.close()


@pytest.mark.asyncio
async def test_reconexao_espera_pendente_drenar():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    ws = h.sockets[0]
    tarefa = asyncio.ensure_future(s.balance())
    await wait_sent(ws, 1)
    reconexao = asyncio.ensure_future(s.connect_and_verify())
    await asyncio.sleep(0.05)
    assert not reconexao.done() and len(h.sockets) == 1
    ws.frames.put_nowait(reply(ws.sent[0]))
    assert (await asyncio.wait_for(tarefa, 5))['balance'] == '10000'
    await asyncio.wait_for(reconexao, 5)
    assert len(h.sockets) == 2 and h.closed == 1
    await s.close()


@pytest.mark.asyncio
async def test_socket_morto_derruba_todos_pendentes():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    ws = h.sockets[0]
    tarefas = [asyncio.ensure_future(s.balance()),
               asyncio.ensure_future(s._portfolio_message())]
    await wait_sent(ws, 2)
    ws.frames.put_nowait(ConnectionError('fixture'))
    for tarefa in tarefas:
        with pytest.raises(DemoReadOnlyError):
            await asyncio.wait_for(tarefa, 5)
    assert h.closed == 1
    await s.close()


@pytest.mark.asyncio
async def test_frame_malformado_derruba_pendentes():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    ws = h.sockets[0]
    tarefas = [asyncio.ensure_future(s.balance()),
               asyncio.ensure_future(s._time_message())]
    await wait_sent(ws, 2)
    ws.frames.put_nowait('{"balance":NaN}')
    for tarefa in tarefas:
        with pytest.raises(DemoReadOnlyError):
            await asyncio.wait_for(tarefa, 5)
    assert h.closed == 1
    await s.close()


@pytest.mark.asyncio
async def test_timeout_recibo_aborta_e_derruba_leitura():
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    ws = h.sockets[0]
    poc = asyncio.ensure_future(s._proposal_open_contract_message(123))
    recibo = asyncio.ensure_future(
        s._await_incoming_message(timeout_s=0.05, req_id=424242))
    await wait_sent(ws, 1)
    with pytest.raises(DemoReadOnlyError):
        await asyncio.wait_for(recibo, 5)
    with pytest.raises(DemoReadOnlyError):
        await asyncio.wait_for(poc, 5)
    assert h.closed == 1
    await s.close()
