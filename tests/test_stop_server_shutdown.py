# v22x36m (ordem 21:54): endpoint versionado de shutdown do stop-server.
# O supervisor encerra o servidor do painel via POST /forex/demo/shutdown
# (sem Stop-Process em nenhuma forma): o serve_forever cai, alive() vira
# False e o loop do main encerra o processo sozinho.
import sys
sys.path.insert(0, '.')
import json
import time
import urllib.error
import urllib.request

from engine.application.forex_demo_stop_server import DemoStopServer


def _srv(tmp_path):
    return DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                          stop_file=tmp_path / 'STOP_DONO',
                          stop_timeout_s=5).start()


def test_endpoint_shutdown_encerra_o_servidor(tmp_path):
    srv = _srv(tmp_path)
    try:
        assert srv.alive()
        url = 'http://127.0.0.1:%d/forex/demo/shutdown' % srv.port
        req = urllib.request.Request(url, method='POST', data=b'{}')
        with urllib.request.urlopen(req, timeout=5) as res:
            body = json.loads(res.read())
            assert res.status == 200
        assert body['ok'] is True
        assert body['shutting_down'] is True
        # O serve_forever cai: o loop do main (while server.alive())
        # termina e o processo pythonw encerra sem Stop-Process.
        for _ in range(100):
            if not srv.alive():
                break
            time.sleep(0.05)
        assert not srv.alive()
    finally:
        srv.stop()


def test_rotas_existentes_intactas_com_a_rota_nova(tmp_path):
    srv = _srv(tmp_path)
    try:
        base = 'http://127.0.0.1:%d' % srv.port
        # GET no shutdown: metodo nao permitido (so POST).
        try:
            urllib.request.urlopen(base + '/forex/demo/shutdown', timeout=5)
            raise AssertionError('GET deveria ser recusado')
        except urllib.error.HTTPError as e:
            assert e.code == 405
        # POST /forex/demo/stop segue gravando STOP_DONO (PARAR TUDO).
        req = urllib.request.Request(base + '/forex/demo/stop',
                                     method='POST', data=b'{}')
        with urllib.request.urlopen(req, timeout=5) as res:
            assert res.status == 200
        assert (tmp_path / 'STOP_DONO').exists()
        # E o servidor segue vivo depois das outras rotas.
        assert srv.alive()
    finally:
        srv.stop()
