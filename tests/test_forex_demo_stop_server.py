"""Testes do backend dedicado /forex/demo/stop (default OFF, loopback only).

O servidor real sobe em porta efemera (0) via urllib; a ponte e uma instancia
real de DemoStopBridge criada sem __init__, com __call__ patchado na classe.
"""
import json
import urllib.error
import urllib.request

import pytest

from engine.application.forex_demo_stop_bridge import DemoStopBridge
from engine.application.forex_demo_stop_server import (
    DemoStopServer,
    create_demo_stop_server,
)

ACK = dict(stopped=True, ack=True, persistent_kill=True, environment='demo',
           execution_allowed=False, purchase_allowed=False)
ERR = dict(stopped=False, ack=False, environment='demo', error='stop_bridge_error')


def _bridge(monkeypatch, result=None, exc=None):
    bridge = DemoStopBridge.__new__(DemoStopBridge)

    async def _call(self):
        if exc is not None:
            raise exc
        return result

    monkeypatch.setattr(DemoStopBridge, '__call__', _call)
    return bridge


def _post(port, path='/forex/demo/stop'):
    req = urllib.request.Request(
        'http://127.0.0.1:%d%s' % (port, path), method='POST', data=b'')
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.loads(res.read()), dict(res.headers)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), dict(e.headers)


def test_factory_off_and_strict_boolean():
    assert create_demo_stop_server(bridge=object(), host='127.0.0.1', port=0) is None
    with pytest.raises(ValueError):
        create_demo_stop_server(enabled=1, bridge=object(), host='127.0.0.1', port=0)


def test_constructor_validation(monkeypatch):
    bridge = _bridge(monkeypatch)
    with pytest.raises(ValueError):
        DemoStopServer(bridge=object(), host='127.0.0.1', port=0)

    class Sub(DemoStopBridge):
        pass

    with pytest.raises(ValueError):
        DemoStopServer(bridge=Sub.__new__(Sub), host='127.0.0.1', port=0)
    with pytest.raises(ValueError):
        DemoStopServer(bridge=bridge, host='0.0.0.0', port=0)
    with pytest.raises(ValueError):
        DemoStopServer(bridge=bridge, host='192.168.0.10', port=0)
    with pytest.raises(ValueError):
        DemoStopServer(bridge=bridge, host='127.0.0.1', port=True)
    with pytest.raises(ValueError):
        DemoStopServer(bridge=bridge, host='127.0.0.1', port=70000)
    with pytest.raises(ValueError):
        DemoStopServer(bridge=bridge, host='127.0.0.1', port=-1)


def test_timeout_validation(monkeypatch):
    bridge = _bridge(monkeypatch)
    for bad in (True, '3', 0, -1, 31, None):
        with pytest.raises(ValueError):
            DemoStopServer(bridge=bridge, host='127.0.0.1', port=0, stop_timeout_s=bad)
    srv = DemoStopServer(bridge=bridge, host='127.0.0.1', port=0, stop_timeout_s=1)
    assert srv._stop_timeout_s == 1.0


def test_live_slow_bridge_is_503_within_timeout(monkeypatch):
    import asyncio as _aio
    import time

    async def _slow(self):
        await _aio.sleep(30)
        return ACK

    bridge = DemoStopBridge.__new__(DemoStopBridge)
    monkeypatch.setattr(DemoStopBridge, '__call__', _slow)
    server = create_demo_stop_server(enabled=True, bridge=bridge, host='127.0.0.1',
                                     port=0, stop_timeout_s=1)
    server.start()
    try:
        start = time.monotonic()
        status, body, _ = _post(server.port)
        elapsed = time.monotonic() - start
        assert status == 503
        assert body == dict(stopped=False, ack=False, environment='demo',
                            error='stop_bridge_error')
        assert elapsed < 10
    finally:
        server.stop()


def test_live_ack_roundtrip(monkeypatch):
    bridge = _bridge(monkeypatch, result=ACK)
    server = create_demo_stop_server(enabled=True, bridge=bridge, host='127.0.0.1', port=0)
    server.start()
    try:
        assert isinstance(server.port, int) and server.port > 0
        status, body, headers = _post(server.port)
        assert status == 200
        # v22x36v (decisão registrada, confirmado com o dono: vale o
        # 'atualizar'): o corpo do stop-server passa a expor
        # real_desativado (shutdown desliga o REAL); so o campo novo no
        # corpo esperado, sem afrouxar nada.
        assert body == dict(ACK, real_desativado=True)
        assert headers.get('Cache-Control') == 'no-store'
    finally:
        server.stop()
        server.stop()  # idempotente


def test_live_bridge_failure_is_503(monkeypatch):
    bridge = _bridge(monkeypatch, result=ERR)
    server = create_demo_stop_server(enabled=True, bridge=bridge, host='127.0.0.1', port=0)
    server.start()
    try:
        status, body, _ = _post(server.port)
        assert status == 503
        assert body == dict(ERR, real_desativado=True)
    finally:
        server.stop()


def test_live_bridge_exception_is_generic_503(monkeypatch):
    bridge = _bridge(monkeypatch, exc=RuntimeError('boom'))
    server = create_demo_stop_server(enabled=True, bridge=bridge, host='127.0.0.1', port=0)
    server.start()
    try:
        status, body, _ = _post(server.port)
        assert status == 503
        assert body == dict(stopped=False, ack=False, environment='demo',
                            error='stop_bridge_error')
    finally:
        server.stop()


def test_live_wrong_path_404_and_get_405(monkeypatch):
    bridge = _bridge(monkeypatch, result=ACK)
    server = create_demo_stop_server(enabled=True, bridge=bridge, host='127.0.0.1', port=0)
    server.start()
    try:
        status, _, _ = _post(server.port, path='/stop')
        assert status == 404
        try:
            urllib.request.urlopen(
                'http://127.0.0.1:%d/forex/demo/stop' % server.port, timeout=5)
            raise AssertionError('GET deveria falhar')
        except urllib.error.HTTPError as e:
            assert e.code == 405
    finally:
        server.stop()


def _post_resume(port):
    return _post(port, path='/forex/demo/resume')


def test_stop_grava_stop_dono_e_resume_remove(monkeypatch, tmp_path):
    # v22x4 (decisão registrada): PARAR TUDO grava STOP_DONO persistente no
    # work_root (sobrevive a reboot; watchdog respeita) e RETOMAR remove.
    bridge = _bridge(monkeypatch, result=dict(ACK))
    stop_file = tmp_path / 'STOP_DONO'
    server = DemoStopServer(bridge=bridge, host='127.0.0.1', port=0,
                            stop_file=stop_file).start()
    try:
        assert not stop_file.exists()
        status, body, _ = _post(server.port)
        assert status == 200
        assert body['ack'] is True and body['stop_file_written'] is True
        assert stop_file.read_text(encoding='utf-8') == 'painel\n'
        status, body, _ = _post_resume(server.port)
        assert status == 200
        assert body == {"resumed": True, "environment": "demo",
                        "stop_file_present": False}
        assert not stop_file.exists()
        # resume idempotente: arquivo ja ausente continua 200
        status, body, _ = _post_resume(server.port)
        assert status == 200 and body['resumed'] is True
    finally:
        server.stop()


def test_stop_sem_stop_file_nao_expoe_resume(monkeypatch):
    bridge = _bridge(monkeypatch, result=dict(ACK))
    server = DemoStopServer(bridge=bridge, host='127.0.0.1', port=0).start()
    try:
        status, body, _ = _post(server.port)
        assert status == 200
        assert 'stop_file_written' not in body
        status, body, _ = _post_resume(server.port)
        assert status == 404 and body == {"detail": "not found"}
    finally:
        server.stop()


def test_stop_file_escrita_falha_nunca_ack(monkeypatch, tmp_path):
    bridge = _bridge(monkeypatch, result=dict(ACK))
    stop_file = tmp_path / 'STOP_DONO'
    server = DemoStopServer(bridge=bridge, host='127.0.0.1', port=0,
                            stop_file=stop_file).start()
    try:
        import engine.application.forex_demo_stop_server as mod
        def _boom(path):
            raise OSError('disco cheio')
        monkeypatch.setattr(mod, '_gravar_stop_file', _boom)
        status, body, _ = _post(server.port)
        assert status == 503
        assert body['ack'] is False
        assert body['error'] == 'stop_file_write_failed'
        assert body['stop_file_written'] is False
    finally:
        server.stop()


def test_stop_file_validacao_estrita(monkeypatch, tmp_path):
    bridge = _bridge(monkeypatch, result=dict(ACK))
    with pytest.raises(ValueError):
        DemoStopServer(bridge=bridge, host='127.0.0.1', port=0,
                       stop_file=str(tmp_path / 'STOP_DONO'))
    with pytest.raises(ValueError):
        DemoStopServer(bridge=bridge, host='127.0.0.1', port=0,
                       stop_file=tmp_path / 'OUTRO_NOME')
    with pytest.raises(ValueError):
        DemoStopServer(bridge=bridge, host='127.0.0.1', port=0,
                       stop_file=tmp_path / 'sem_dir' / 'STOP_DONO')


def test_modo_arquivo_sem_bridge(tmp_path):
    # v22x4 (decisão registrada): modo ARQUIVO (ensaio1/producao) - sem
    # bridge sqlite; o STOP_DONO gravado e a parada persistente.
    stop_file = tmp_path / 'STOP_DONO'
    server = DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                            stop_file=stop_file).start()
    try:
        status, body, _ = _post(server.port)
        assert status == 200
        assert body['stopped'] is True and body['ack'] is True
        assert body['stop_file_written'] is True
        assert body['execution_allowed'] is False
        assert body['purchase_allowed'] is False
        assert stop_file.read_text(encoding='utf-8') == 'painel\n'
        status, body, _ = _post_resume(server.port)
        assert status == 200 and body['resumed'] is True
        assert not stop_file.exists()
    finally:
        server.stop()


def test_modo_arquivo_exige_stop_file():
    with pytest.raises(ValueError):
        DemoStopServer(bridge=None, host='127.0.0.1', port=0)


def test_main_work_root_invalido_falha_fechado(tmp_path):
    import engine.application.forex_demo_stop_server as mod
    # main() bloqueia no loop; aqui provamos que work_root invalido
    # falha fechado ANTES de subir o servidor.
    with pytest.raises(SystemExit):
        mod.main(['--work-root', str(tmp_path / 'inexistente'),
                  '--port', '0'])


def test_shutdown_sinaliza_runner_sem_tocar_sentinela(tmp_path):
    # v22x36y (decisão registrada): o endpoint de shutdown, em modo
    # ARQUIVO, grava ENCERRAR_RUNNER (irmao do STOP_DONO) para o runner
    # encerrar gracioso - e NUNCA toca a sentinela sagrada STOP_DONO.
    bridge = _bridge(monkeypatch_factory := None, result=dict(ACK)) if False else None
    stop_file = tmp_path / 'STOP_DONO'
    server = DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                            stop_file=stop_file).start()
    try:
        status, body, _ = _post(server.port, path='/forex/demo/shutdown')
        assert status == 200
        assert body['ok'] is True and body['shutting_down'] is True
        assert body['runner_signaled'] is True
        assert (tmp_path / 'ENCERRAR_RUNNER').exists()
        assert not stop_file.exists()
    finally:
        server.stop()
