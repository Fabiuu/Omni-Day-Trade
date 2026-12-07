import ast
import asyncio
import json
import errno
import socket
from pathlib import Path

import httpx
import pytest

import scripts.aceite_1_live_demo as runner
import test_aceite1_fixes_driver as fx
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.http11 import Response


def _arvore():
    caminho = Path(__file__).resolve().parents[1] / 'scripts' / 'aceite_1_live_demo.py'
    return ast.parse(caminho.read_text(encoding='utf-8'))


def _e_emit_session_failed(no):
    return (
        isinstance(no, ast.Return)
        and isinstance(no.value, ast.Call)
        and isinstance(no.value.func, ast.Name)
        and no.value.func.id == '_emit'
        and no.value.args
        and isinstance(no.value.args[0], ast.Constant)
        and no.value.args[0].value == 'session_failed'
    )


def _log_cycle_com_causa(no):
    if not (
        isinstance(no, ast.Expr)
        and isinstance(no.value, ast.Call)
        and isinstance(no.value.func, ast.Name)
        and no.value.func.id == 'log_cycle'
    ):
        return False
    for kw in no.value.keywords:
        if kw.arg != 'gate_reason':
            continue
        valor = kw.value
        if isinstance(valor, ast.Constant) and str(valor.value).startswith('session_failed_'):
            return True
        if (
            isinstance(valor, ast.Call)
            and isinstance(valor.func, ast.Name)
            and valor.func.id == '_causa_session_failed'
        ):
            return True
    return False


def test_todo_emit_session_failed_registra_a_causa_antes():
    total = 0
    for pai in ast.walk(_arvore()):
        for campo in ('body', 'orelse', 'finalbody'):
            corpo = getattr(pai, campo, None)
            if not isinstance(corpo, list):
                continue
            for i, no in enumerate(corpo):
                if _e_emit_session_failed(no):
                    total += 1
                    assert i > 0 and _log_cycle_com_causa(corpo[i - 1])
    assert total == 7


@pytest.mark.asyncio
async def test_queda_de_rede_no_connect_registra_session_failed_rede(
    tmp_path, capsys
):
    class SessaoSemRede:
        async def connect_and_verify(self):
            raise ConnectionError('rede fora')

        def stop(self):
            pass

        async def close(self):
            pass

    clock = {'utc': 1000770.0, 'mono': 500.0}

    async def fake_sleep(d):
        clock['mono'] += max(d, 0.001)
        await asyncio.sleep(0)

    async def fake_pump(feeds, sf):
        return None

    code = await runner.run(
        session_factory=lambda args: SessaoSemRede(),
        llm_factory=lambda args: fx.dry.FakeLlm(),
        calendar_factory=lambda: None,
        sleep=fake_sleep,
        feed_pump=fake_pump,
        utc=lambda: clock['utc'],
        now_ms=lambda: int(clock['utc'] * 1000),
        monotonic=lambda: clock['mono'],
        feeds_factory=lambda: {},
        argv=[
            '--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
            '--pin', 'DOT_TEST', '--llm-service', 'lsvc',
            '--llm-username', 'lusr',
            '--db-path', str(tmp_path / 'a.sqlite'),
            '--work-root', str(tmp_path / 'work'),
            '--max-minutes', '1',
        ],
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 1
    assert out['status'] == 'session_failed'
    linhas = [
        json.loads(texto)
        for texto in (tmp_path / 'work' / 'cycle-log.jsonl')
        .read_text(encoding='utf-8')
        .splitlines()
    ]
    assert any(
        linha.get('gate_reason') == 'session_failed_rede' for linha in linhas
    )


def test_causa_rede_websockets_connection_closed():
    assert runner._causa_session_failed(ConnectionClosed(None, None)) == 'session_failed_rede'


def test_causa_rede_websockets_invalid_status():
    resposta = Response(502, 'Bad Gateway', Headers())
    assert runner._causa_session_failed(InvalidStatus(resposta)) == 'session_failed_rede'


def test_causa_rede_aiohttp_client_error():
    classe = type('ClientError', (Exception,), {'__module__': 'aiohttp.client_exceptions'})
    assert runner._causa_session_failed(classe('x')) == 'session_failed_rede'


def test_causa_rede_asyncio_timeout():
    assert runner._causa_session_failed(asyncio.TimeoutError()) == 'session_failed_rede'


def test_causa_rede_dns_gaierror():
    assert runner._causa_session_failed(socket.gaierror(-2, 'Name or service not known')) == 'session_failed_rede'


def test_causa_outro_value_error():
    assert runner._causa_session_failed(ValueError('x')) == 'session_failed_outro'

@pytest.mark.parametrize('erro', [PermissionError(13, 'negado'), FileNotFoundError(2, 'sem arquivo'), OSError(errno.ENOSPC, 'disco cheio')])
def test_causa_outro_oserror_que_nao_e_de_rede(erro):
    assert runner._causa_session_failed(erro) == 'session_failed_outro'


@pytest.mark.parametrize('numero', [errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ECONNREFUSED, errno.ECONNRESET, errno.ETIMEDOUT, errno.ENETDOWN, errno.ECONNABORTED])
def test_causa_rede_oserror_com_errno_de_rede(numero):
    assert runner._causa_session_failed(OSError(numero, 'x')) == 'session_failed_rede'


def test_causa_rede_connection_error_e_socket_herror():
    assert runner._causa_session_failed(ConnectionResetError()) == 'session_failed_rede'
    assert runner._causa_session_failed(socket.herror(1, 'x')) == 'session_failed_rede'


@pytest.mark.parametrize('codigo', [500, 502, 503, 429])
def test_causa_rede_invalid_status_5xx_e_429(codigo):
    resposta = Response(codigo, 'x', Headers())
    assert runner._causa_session_failed(InvalidStatus(resposta)) == 'session_failed_rede'


@pytest.mark.parametrize('codigo', [401, 403, 404])
def test_causa_auth_invalid_status_4xx(codigo):
    resposta = Response(codigo, 'x', Headers())
    assert runner._causa_session_failed(InvalidStatus(resposta)) == 'session_failed_auth'


@pytest.mark.parametrize('erro', [httpx.ConnectError('x'), httpx.ReadTimeout('x'), httpx.ConnectTimeout('x')])
def test_causa_rede_httpx_transport_error(erro):
    assert runner._causa_session_failed(erro) == 'session_failed_rede'


def test_causa_outro_httpx_http_status_error():
    pedido = httpx.Request('GET', 'http://exemplo.invalid')
    erro = httpx.HTTPStatusError('x', request=pedido, response=httpx.Response(500, request=pedido))
    assert runner._causa_session_failed(erro) == 'session_failed_outro'

