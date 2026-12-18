# issue 65: limite de perda manual editavel na engrenagem LOCAL,
# sem depender do relay. Rota loopback do stop-server grava o
# pendente em odt-config.json (mesma fila do comando remoto); o
# runner valida e promove. Nenhuma ordem, nenhum REAL tocado.
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from engine.application.forex_demo_stop_server import DemoStopServer


@pytest.fixture()
def servidor(tmp_path):
    srv = DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                         stop_file=tmp_path / 'STOP_DONO').start()
    yield srv, tmp_path
    srv.stop()


def _req(port, metodo, corpo=None):
    dados = None if corpo is None else json.dumps(corpo).encode()
    req = urllib.request.Request(
        'http://127.0.0.1:%d/forex/demo/limite' % port, method=metodo,
        data=dados, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _cfg(tmp_path):
    return json.loads((tmp_path / 'odt-config.json').read_text())


def test_post_diario_grava_pendente_e_get_mostra(servidor):
    srv, tmp_path = servidor
    status, corpo = _req(srv.port, 'POST', {
        'kind': 'set_limite_diario', 'valor': '10.50', 'origem': 'humano'})
    assert status == 200 and corpo['ok'] is True
    assert corpo['limite_perda_diaria_usd_pendente'] == '10.50'
    assert _cfg(tmp_path)['limite_perda_diaria_usd_pendente'] == '10.50'
    status, corpo = _req(srv.port, 'GET')
    assert status == 200 and corpo['real_ativo'] is False
    assert corpo['limite_perda_diaria_usd'] is None
    assert corpo['limite_perda_diaria_usd_pendente'] == '10.50'
    assert corpo['limite_perda_sessao_usd_pendente'] is None


def test_desligar_com_vazio_nunca_bloqueia(servidor):
    srv, tmp_path = servidor
    _req(srv.port, 'POST', {'kind': 'set_limite_sessao', 'valor': '5',
                            'origem': 'humano'})
    status, corpo = _req(srv.port, 'POST', {
        'kind': 'set_limite_sessao', 'valor': '', 'origem': 'humano'})
    assert status == 200
    assert corpo['limite_perda_sessao_usd_pendente'] is None
    assert _cfg(tmp_path)['limite_perda_sessao_usd_pendente'] == ''


@pytest.mark.parametrize('corpo', [
    {'kind': 'set_limite_diario', 'valor': '0', 'origem': 'humano'},
    {'kind': 'set_limite_diario', 'valor': '-3', 'origem': 'humano'},
    {'kind': 'set_limite_diario', 'valor': '1.005', 'origem': 'humano'},
    {'kind': 'set_limite_diario', 'valor': 'abc', 'origem': 'humano'},
    {'kind': 'set_limite_diario', 'valor': 10, 'origem': 'humano'},
    {'kind': 'outro', 'valor': '10', 'origem': 'humano'},
    {'valor': '10', 'origem': 'humano'},
])
def test_formato_invalido_recusa_sem_gravar(servidor, corpo):
    srv, tmp_path = servidor
    status, resposta = _req(srv.port, 'POST', corpo)
    assert status == 400 and resposta['error'] == 'limite_formato'
    assert not (tmp_path / 'odt-config.json').exists()


def test_exclusividade_sessao_x_diario(servidor):
    srv, tmp_path = servidor
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'limite_perda_sessao_usd': '7'}))
    status, resposta = _req(srv.port, 'POST', {
        'kind': 'set_limite_diario', 'valor': '10', 'origem': 'humano'})
    assert status == 409
    assert resposta['error'] == 'limite_exclusividade'
    assert 'limite_perda_diaria_usd_pendente' not in _cfg(tmp_path)


def test_real_ativo_exige_origem_humano(servidor, monkeypatch):
    srv, tmp_path = servidor
    from engine.ops import real_config
    monkeypatch.setattr(real_config, 'carregar',
                        lambda root=None: {'real_ativo': True})
    monkeypatch.setattr(real_config, 'ativo_e_valido', lambda cfg: True)
    status, resposta = _req(srv.port, 'POST', {
        'kind': 'set_limite_diario', 'valor': '10', 'origem': 'agente'})
    assert status == 403
    assert resposta['error'] == 'limite_real_sem_humano'
    assert not (tmp_path / 'odt-config.json').exists()
    status, _ = _req(srv.port, 'POST', {
        'kind': 'set_limite_diario', 'valor': '10', 'origem': 'humano'})
    assert status == 200


def test_engrenagem_e_rota_next_fiadas_no_local():
    raiz = Path(__file__).resolve().parents[1]
    rota = (raiz / 'web/app/api/forex/limite/route.ts').read_text()
    assert '/forex/demo/limite' in rota
    assert 'requireOwner' in rota and 'csrfFailure' in rota
    ui = (raiz / 'web/app/config/config-extras.tsx').read_text()
    assert "fetch('/api/forex/limite'" in ui
    assert 'os limites só mudam pelo relay' not in ui
