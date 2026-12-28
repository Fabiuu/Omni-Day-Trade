"""Assistente de primeira vez visivel: o GET de status monta no painel
local sem OMNIDAYT_CONFIG_LOCAL (sem chave escondida) e alimenta o
aviso da tela principal; as rotas de escrita seguem gated. Local
Linux; Credential Manager e Windows nao provados aqui."""
import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from engine.api import primeiro_uso
from engine.application import windows_credential as cred

RAIZ = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture()
def painel(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
    monkeypatch.delenv('OMNIDAYT_DB', raising=False)
    monkeypatch.delenv('OMNIDAYT_PAINEL_ESTATICO_DIR', raising=False)
    monkeypatch.delenv('OMNIDAYT_CONFIG_LOCAL', raising=False)
    monkeypatch.setattr(cred, 'ler_credencial', lambda alvo: None)
    from engine.api.painel_readonly import create_app
    return create_app


def _rotas(app):
    return [(getattr(r, 'path', ''), tuple(sorted(getattr(r, 'methods', ()) or ())))
            for r in app.router.routes]


def test_status_visivel_sem_chave_escondida(painel):
    assert callable(primeiro_uso.add_rota_status)
    app = painel()
    rotas = _rotas(app)
    assert ('/config/primeiro-uso/status', ('GET',)) in rotas
    j = TestClient(app).get('/config/primeiro-uso/status').json()
    assert j['mostrar_assistente'] is True
    assert j['concluida'] is False
    assert j['pronto'] is False
    assert j['rota_assistente'] == '/config'
    assert j['modo_padrao'] == 'DEMO'
    assert j['sinais'] == {'token_demo_no_cofre': False,
                           'senha_backup_no_cofre': False}


def test_escrita_segue_gated_sem_env(painel):
    app = painel()
    caminhos = {caminho for caminho, _metodos in _rotas(app)}
    assert '/config/primeiro-uso/teste-restore' not in caminhos
    assert '/config/primeiro-uso/termos' not in caminhos
    assert '/config/token-demo/status' not in caminhos
    api = TestClient(app)
    assert api.post('/config/primeiro-uso/termos',
                    json={'aceito': True}).status_code == 404


def test_status_nao_vaza_segredo(painel, monkeypatch):
    monkeypatch.setattr(cred, 'ler_credencial', lambda alvo: 'SEGREDO-XYZ')
    r = TestClient(painel()).get('/config/primeiro-uso/status')
    assert 'SEGREDO-XYZ' not in r.text
    assert r.json()['sinais']['token_demo_no_cofre'] is True


def test_concluida_com_pendentes_nao_esconde_o_assistente(
        painel, tmp_path):
    # lacuna primeiro uso: concluida legada com etapa obrigatoria
    # pendente nao pode esconder o assistente
    (tmp_path / 'config-local.json').write_text(
        json.dumps({'concluida': True}), encoding='utf-8')
    j = TestClient(painel()).get('/config/primeiro-uso/status').json()
    assert j['concluida'] is True
    assert j['mostrar_assistente'] is True


def test_pronto_esconde_o_assistente(painel, tmp_path):
    from engine.ops.setup_state import REQUIRED_STEPS, SetupState
    estado = SetupState(tmp_path / 'setup-state.json')
    for etapa in REQUIRED_STEPS:
        estado.mark(etapa, 'ok', proof='prova_teste', now=1)
    (tmp_path / 'config-local.json').write_text(
        json.dumps({'concluida': True}), encoding='utf-8')
    j = TestClient(painel()).get('/config/primeiro-uso/status').json()
    assert j['pronto'] is True
    assert j['mostrar_assistente'] is False


def test_concluida_tipo_errado_nao_esconde(painel, tmp_path):
    (tmp_path / 'config-local.json').write_text(
        json.dumps({'concluida': 'true'}), encoding='utf-8')
    j = TestClient(painel()).get('/config/primeiro-uso/status').json()
    assert j['concluida'] is False
    assert j['mostrar_assistente'] is True


def test_com_env_status_registrado_uma_vez_e_escrita_presente(
        painel, monkeypatch):
    monkeypatch.setenv('OMNIDAYT_CONFIG_LOCAL', '1')
    app = painel()
    rotas = _rotas(app)
    assert rotas.count(('/config/primeiro-uso/status', ('GET',))) == 1
    caminhos = {caminho for caminho, _metodos in rotas}
    assert '/config/primeiro-uso/teste-restore' in caminhos
    assert '/config/primeiro-uso/termos' in caminhos


def test_tela_principal_tem_chamador_real_do_aviso():
    home = (RAIZ / 'web/app/home-client.tsx').read_text(encoding='utf-8')
    assert "import PrimeiroUsoAviso from './PrimeiroUsoAviso'" in home
    assert '<PrimeiroUsoAviso />' in home
    aviso = (RAIZ / 'web/app/PrimeiroUsoAviso.tsx').read_text(
        encoding='utf-8')
    assert "fetch('/config/primeiro-uso/status'" in aviso
    assert 'Primeira vez no Omni?' in aviso
    assert 'Abrir assistente de configuração' in aviso
