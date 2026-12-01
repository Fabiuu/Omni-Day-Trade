# v22x36n (decisão registrada): UI LOCAL de ativacao do modo REAL no stop-server.
# Tela GET /forex/real (stake, limite e pin na mesma tela, botao 'Ligar',
# SEM confirmacao dupla) + rota POST /forex/real/activate. Vazio ou
# invalido NAO ativa (fail-closed). A rota NUNCA compra: so grava o
# estado via real_config.ativar. PARAR TUDO (v22x37) segue desativando.
import sys
sys.path.insert(0, '.')
import json
import urllib.error
import urllib.parse
import urllib.request

from engine.application.forex_demo_stop_server import DemoStopServer
from engine.ops import real_config


def _srv(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_REAL_CONFIG_ROOT', str(tmp_path))
    return DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                          stop_file=tmp_path / 'STOP_DONO',
                          stop_timeout_s=5).start()


def _post(url, corpo, headers):
    data = corpo.encode('utf-8')
    req = urllib.request.Request(url, method='POST', data=data,
                                 headers=headers)
    return urllib.request.urlopen(req, timeout=5)


def test_ativa_com_params_validos_e_resposta_sem_segredos(tmp_path,
                                                          monkeypatch):
    srv = _srv(tmp_path, monkeypatch)
    try:
        base = 'http://127.0.0.1:%d' % srv.port
        corpo = json.dumps({"stake_usd": "10", "limite_diario_usd": "50",
                            "account_pin": "pin-teste-ui"})
        with _post(base + '/forex/real/activate', corpo,
                   {'Content-Type': 'application/json'}) as res:
            body = json.loads(res.read())
            assert res.status == 200
        assert body['ok'] is True
        assert body['real_ativo'] is True
        # Segredos/params NUNCA voltam no response.
        assert 'pin-teste-ui' not in json.dumps(body)
        # v22x37zn (decisão registrada): o valor e checado de forma exata (nenhum
        # numero do JSON e igual ao stake); o epoch do response pode conter
        # "10" como substring sem ser vazamento. A varredura de segredos
        # segue no JSON inteiro (pin acima).
        import re
        assert not re.search(r'(?<![0-9.])10(?![0-9])', json.dumps(body)), body
        # Estado gravado e valido (o executor REAL so roda com isto).
        cfg = real_config.carregar(tmp_path)
        assert real_config.ativo_e_valido(cfg) is True
        assert cfg['real_ativo'] is True
    finally:
        srv.stop()


def test_vazio_ou_invalido_nao_ativa(tmp_path, monkeypatch):
    srv = _srv(tmp_path, monkeypatch)
    try:
        base = 'http://127.0.0.1:%d' % srv.port
        for corpo in (
            json.dumps({"stake_usd": "", "limite_diario_usd": "50",
                        "account_pin": "pin-x"}),
            json.dumps({"stake_usd": "10", "limite_diario_usd": "0",
                        "account_pin": "pin-x"}),
            json.dumps({"stake_usd": "10", "limite_diario_usd": "50",
                        "account_pin": "  "}),
            json.dumps({"stake_usd": "abc", "limite_diario_usd": "50",
                        "account_pin": "pin-x"}),
            '{}',
        ):
            try:
                _post(base + '/forex/real/activate', corpo,
                      {'Content-Type': 'application/json'})
                raise AssertionError('deveria recusar: %s' % corpo)
            except urllib.error.HTTPError as e:
                assert e.code == 400
                assert json.loads(e.read())['error'] == \
                    'parametros_invalidos'
        # Nada ativou: fail-closed.
        cfg = real_config.carregar(tmp_path)
        assert cfg['real_ativo'] is False
        assert real_config.ativo_e_valido(cfg) is False
    finally:
        srv.stop()


def test_fluxo_do_clique_form_urlencoded(tmp_path, monkeypatch):
    srv = _srv(tmp_path, monkeypatch)
    try:
        base = 'http://127.0.0.1:%d' % srv.port
        # Clique valido: form -> 303 -> tela mostra REAL LIGADO.
        form = urllib.parse.urlencode(
            {'stake_usd': '10', 'limite_diario_usd': '50',
             'account_pin': 'pin-teste-ui'})
        with _post(base + '/forex/real/activate', form,
                   {'Content-Type':
                    'application/x-www-form-urlencoded'}) as res:
            html = res.read().decode('utf-8')
            assert res.status == 200  # urllib seguiu o 303
        assert 'REAL LIGADO' in html
        assert 'pin-teste-ui' not in html
        # Clique invalido: 303 -> tela mostra a recusa e NAO ativa.
        real_config.desativar(tmp_path)
        form = urllib.parse.urlencode(
            {'stake_usd': '', 'limite_diario_usd': '',
             'account_pin': ''})
        with _post(base + '/forex/real/activate', form,
                   {'Content-Type':
                    'application/x-www-form-urlencoded'}) as res:
            html = res.read().decode('utf-8')
        assert 'RECUSADO' in html
        assert real_config.carregar(tmp_path)['real_ativo'] is False
    finally:
        srv.stop()


def test_tela_e_status_e_parar_tudo_desativa(tmp_path, monkeypatch):
    srv = _srv(tmp_path, monkeypatch)
    try:
        base = 'http://127.0.0.1:%d' % srv.port
        # Tela desligada por padrao (fail-closed).
        with urllib.request.urlopen(base + '/forex/real',
                                    timeout=5) as res:
            html = res.read().decode('utf-8')
            assert res.status == 200
            assert 'text/html' in res.headers['Content-Type']
        assert 'Ligar REAL' in html
        assert 'REAL DESLIGADO' in html
        with urllib.request.urlopen(base + '/forex/real/status',
                                    timeout=5) as res:
            st = json.loads(res.read())
        assert st['real_ativo'] is False
        assert st['ativo_e_valido'] is False
        # Ativa, depois PARAR TUDO (rota demo/stop) desativa o REAL.
        corpo = json.dumps({"stake_usd": "10", "limite_diario_usd": "50",
                            "account_pin": "pin-teste-ui"})
        with _post(base + '/forex/real/activate', corpo,
                   {'Content-Type': 'application/json'}):
            pass
        assert real_config.carregar(tmp_path)['real_ativo'] is True
        with _post(base + '/forex/demo/stop', '{}',
                   {'Content-Type': 'application/json'}) as res:
            body = json.loads(res.read())
        assert body['real_desativado'] is True
        assert real_config.carregar(tmp_path)['real_ativo'] is False
        assert (tmp_path / 'STOP_DONO').exists()
    finally:
        srv.stop()
