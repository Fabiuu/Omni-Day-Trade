"""Primeiro uso ligado ao SetupState. Local Linux; Credential Manager e
Windows nao provados aqui."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import engine.api.config_local as cl
from engine.application import windows_credential as cred

SENHA = 'senha-falsa-de-teste-123456'


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
    monkeypatch.setattr(cred, 'ler_credencial', lambda alvo: None)
    a = FastAPI()
    cl.add_rotas(a, host='127.0.0.1')
    return TestClient(a)


def test_status_inicial_tudo_pendente(api):
    j = api.get('/config/primeiro-uso/status').json()
    assert j['pronto'] is False
    assert all(e['status'] == 'pendente' for e in j['etapas'].values())
    assert j['sinais'] == {'token_demo_no_cofre': False,
                           'senha_backup_no_cofre': False}


def test_sinais_nao_vazam_segredo(api, monkeypatch):
    monkeypatch.setattr(cred, 'ler_credencial', lambda alvo: 'SEGREDO-XYZ')
    r = api.get('/config/primeiro-uso/status')
    assert 'SEGREDO-XYZ' not in r.text
    assert r.json()['sinais']['senha_backup_no_cofre'] is True


def test_restore_sem_senha_falha_honesto(api, monkeypatch):
    monkeypatch.delenv('OMNI_BACKUP_PASS', raising=False)
    j = api.post('/config/primeiro-uso/teste-restore').json()
    assert j == {'ok': False, 'motivo': 'senha_backup_ausente'}
    e = api.get('/config/primeiro-uso/status').json()['etapas']
    assert e['backup_recovery']['status'] == 'falha'


def test_restore_real_isolado_marca_ok_e_limpa(api, monkeypatch, tmp_path):
    monkeypatch.setenv('OMNI_BACKUP_PASS', SENHA)
    ativo = tmp_path / 'ativo.db'
    ativo.write_bytes(b'dado ativo')
    j = api.post('/config/primeiro-uso/teste-restore').json()
    assert j == {'ok': True}
    e = api.get('/config/primeiro-uso/status').json()['etapas']
    assert e['backup_recovery']['status'] == 'ok'
    assert e['backup_recovery']['proof'] == 'restore_verificado_em_teste'
    assert ativo.read_bytes() == b'dado ativo'
    sobras = [p.name for p in tmp_path.iterdir()
              if p.name.startswith('.primeiro-uso-teste-')]
    assert sobras == []


def test_termos_so_com_aceite_explicito(api):
    for corpo in ({}, {'aceito': 'true'}, {'aceito': 1}, {'aceito': False}):
        assert api.post('/config/primeiro-uso/termos',
                        json=corpo).json()['ok'] is False
    e = api.get('/config/primeiro-uso/status').json()['etapas']
    assert e['termos_cboe']['status'] == 'falha'
    assert api.post('/config/primeiro-uso/termos',
                    json={'aceito': True}).json() == {'ok': True}
    e = api.get('/config/primeiro-uso/status').json()['etapas']
    assert e['termos_cboe']['status'] == 'ok'


def test_pronto_so_com_todas_as_provas(api):
    assert api.get('/config/primeiro-uso/status').json()['pronto'] is False
