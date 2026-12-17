"""Atualizacao 1 clique com botao no painel: o GET de status monta
sem chave escondida e alimenta o botao visivel da tela principal; o
POST que dispara o updater existente so existe gated (app local
instalado) e recusa sem layout provado ou sem atualizacao valida.
Nenhum disparo real aqui: _disparar e trocado por registro."""
import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from engine.api import atualizacao

RAIZ = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture()
def instalacao(tmp_path, monkeypatch):
    """Layout instalado minimo: work/ ao lado de updater.py, VERSION
    e python/pythonw.exe, com atualizacao disponivel valida."""
    work = tmp_path / 'work'
    work.mkdir()
    (tmp_path / 'updater.py').write_text('# updater\n', encoding='utf-8')
    (tmp_path / 'VERSION').write_text('1.1.0\n', encoding='utf-8')
    (tmp_path / 'python').mkdir()
    (tmp_path / 'python' / 'pythonw.exe').write_text(
        'x', encoding='utf-8')
    (work / 'update-disponivel.json').write_text(json.dumps(
        {'status': 'disponivel', 'versao': '1.2.0', 'atual': '1.1.0',
         'ts': 1}), encoding='utf-8')
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(work))
    monkeypatch.delenv('OMNIDAYT_DB', raising=False)
    monkeypatch.delenv('OMNIDAYT_PAINEL_ESTATICO_DIR', raising=False)
    monkeypatch.delenv('OMNIDAYT_CONFIG_LOCAL', raising=False)
    monkeypatch.setattr(atualizacao, '_ultimo_disparo', float('-inf'))
    disparos = []
    monkeypatch.setattr(
        atualizacao, '_disparar',
        lambda comando, cwd: disparos.append((comando, cwd)))
    from engine.api.painel_readonly import create_app
    return create_app, disparos, tmp_path, work


def _rotas(app):
    return [(getattr(r, 'path', ''),
             tuple(sorted(getattr(r, 'methods', ()) or ())))
            for r in app.router.routes]


def test_status_visivel_sem_chave_escondida(instalacao):
    create_app, disparos, _tmp, _work = instalacao
    app = create_app()
    assert ('/config/atualizacao/status', ('GET',)) in _rotas(app)
    j = TestClient(app).get('/config/atualizacao/status').json()
    assert j == {'disponivel': True, 'versao': '1.2.0', 'atual': '1.1.0',
                 'pode_atualizar': True}
    assert disparos == []


def test_disparo_segue_gated_sem_env(instalacao):
    create_app, disparos, _tmp, _work = instalacao
    app = create_app()
    assert '/config/atualizacao/instalar' not in {
        caminho for caminho, _metodos in _rotas(app)}
    r = TestClient(app).post('/config/atualizacao/instalar',
                             json={'confirmar': True})
    assert r.status_code == 404
    assert disparos == []


def test_um_clique_dispara_comando_fixo_do_updater(
        instalacao, monkeypatch):
    create_app, disparos, tmp_path, _work = instalacao
    monkeypatch.setenv('OMNIDAYT_CONFIG_LOCAL', '1')
    app = create_app()
    assert _rotas(app).count(('/config/atualizacao/status', ('GET',))) == 1
    r = TestClient(app).post('/config/atualizacao/instalar',
                             json={'confirmar': True})
    assert r.status_code == 200
    assert r.json() == {'ok': True, 'versao': '1.2.0', 'atual': '1.1.0'}
    # Mesmo comando fixo do menu da bandeja/atalho: sem shell, sem
    # versao/caminho/modo vindos do cliente.
    assert disparos == [(
        [str(tmp_path / 'python' / 'pythonw.exe'),
         str(tmp_path / 'updater.py'),
         '--install-dir', str(tmp_path), '--modo', 'zip',
         '--repo', 'Fabiuu/Omni-Day-Trade'],
        tmp_path)]


def test_clique_repetido_nao_dispara_de_novo(instalacao, monkeypatch):
    create_app, disparos, _tmp, _work = instalacao
    monkeypatch.setenv('OMNIDAYT_CONFIG_LOCAL', '1')
    api = TestClient(create_app())
    assert api.post('/config/atualizacao/instalar',
                    json={'confirmar': True}).status_code == 200
    r = api.post('/config/atualizacao/instalar', json={'confirmar': True})
    assert r.status_code == 409
    assert len(disparos) == 1


def test_corpo_fora_do_contrato_recusa(instalacao, monkeypatch):
    create_app, disparos, _tmp, _work = instalacao
    monkeypatch.setenv('OMNIDAYT_CONFIG_LOCAL', '1')
    api = TestClient(create_app())
    for corpo in ({}, {'confirmar': 'true'}, {'confirmar': True,
                                               'versao': '9.9.9'},
                  {'confirmar': True, 'modo': 'setup'}):
        r = api.post('/config/atualizacao/instalar', json=corpo)
        assert r.status_code == 422, corpo
    assert disparos == []


def test_sem_atualizacao_valida_recusa(instalacao, monkeypatch):
    create_app, disparos, _tmp, work = instalacao
    monkeypatch.setenv('OMNIDAYT_CONFIG_LOCAL', '1')
    for dados in (None,
                  {'status': 'disponivel', 'versao': '1.1.0',
                   'atual': '1.1.0'},
                  {'status': 'disponivel', 'versao': 'x', 'atual': '1.1.0'},
                  {'status': 'outro', 'versao': '1.2.0', 'atual': '1.1.0'}):
        alvo = work / 'update-disponivel.json'
        if dados is None:
            alvo.write_text('nao-json', encoding='utf-8')
        else:
            alvo.write_text(json.dumps(dados), encoding='utf-8')
        api = TestClient(create_app())
        j = api.get('/config/atualizacao/status').json()
        assert j['disponivel'] is False, dados
        r = api.post('/config/atualizacao/instalar',
                     json={'confirmar': True})
        assert r.status_code == 409, dados
    assert disparos == []


def test_sem_layout_instalado_recusa(instalacao, monkeypatch):
    create_app, disparos, tmp_path, _work = instalacao
    monkeypatch.setenv('OMNIDAYT_CONFIG_LOCAL', '1')
    (tmp_path / 'python' / 'pythonw.exe').unlink()
    api = TestClient(create_app())
    j = api.get('/config/atualizacao/status').json()
    assert j['disponivel'] is True
    assert j['pode_atualizar'] is False
    r = api.post('/config/atualizacao/instalar', json={'confirmar': True})
    assert r.status_code == 503
    assert disparos == []


def test_tela_principal_tem_botao_real():
    home = (RAIZ / 'web/app/home-client.tsx').read_text(encoding='utf-8')
    assert "import AtualizacaoAviso from './AtualizacaoAviso'" in home
    assert '<AtualizacaoAviso />' in home
    aviso = (RAIZ / 'web/app/AtualizacaoAviso.tsx').read_text(
        encoding='utf-8')
    assert "fetch('/config/atualizacao/status'" in aviso
    assert "fetch('/config/atualizacao/instalar'" in aviso
    assert 'Atualizar agora' in aviso
    assert 'confirmar: true' in aviso
