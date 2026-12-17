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


def test_escritas_de_prova_passam_pelo_first_use_flow(api, monkeypatch):
    # lote A: termos e teste-restore delegam ao run_first_use
    import engine.ops.first_use_flow as fluxo
    chamadas = []
    original = fluxo.run_first_use

    def espiao(state, **kw):
        chamadas.append(sorted(kw))
        return original(state, **kw)

    monkeypatch.setattr(fluxo, 'run_first_use', espiao)
    assert api.post('/config/primeiro-uso/termos',
                    json={'aceito': True}).json() == {'ok': True}
    monkeypatch.delenv('OMNI_BACKUP_PASS', raising=False)
    j = api.post('/config/primeiro-uso/teste-restore').json()
    assert j == {'ok': False, 'motivo': 'senha_backup_ausente'}
    assert ['now', 'terms_accept'] in chamadas
    assert ['backup_verifier', 'now'] in chamadas
    e = api.get('/config/primeiro-uso/status').json()['etapas']
    assert e['termos_cboe']['status'] == 'ok'
    assert e['backup_recovery']['reason'] == 'senha_backup_ausente'


def test_diagnostico_offline_ligado_sem_promover(api, monkeypatch):
    # lote A: rota de escrita gated roda setup_checks; sinal local
    # nunca vira ok e etapas sem prova offline nao sao tocadas
    import engine.ops.setup_checks as checks
    chamadas = []
    original = checks.run_offline_checks

    def espiao(root, state, store=None, *, now):
        chamadas.append(now)
        return original(root, state, store, now=now)

    monkeypatch.setattr(checks, 'run_offline_checks', espiao)
    j = api.post('/config/primeiro-uso/diagnostico-offline').json()
    assert len(chamadas) == 1
    assert j['diagnosticos']['deriv_demo'] == 'guarda_local_ok'
    assert j['diagnosticos']['backup_recovery'] == 'nenhum_backup_local'
    assert j['pronto'] is False
    assert all(e['status'] != 'ok' for e in j['etapas'].values())
    assert j['etapas']['backup_recovery']['status'] == 'indisponivel'
    assert j['etapas']['google']['status'] == 'pendente'
    assert 'zep' not in j['etapas']  # etapa fantasma removida


def test_diagnostico_offline_nao_rebaixa_ok(api):
    # lote A: depois da prova, diagnostico falhando nao apaga o ok
    assert api.post('/config/primeiro-uso/termos',
                    json={'aceito': True}).json() == {'ok': True}
    j = api.post('/config/primeiro-uso/diagnostico-offline').json()
    assert j['diagnosticos']['termos_cboe'] == \
        'resumo_termos_ausente_ou_incompleto'
    assert j['etapas']['termos_cboe']['status'] == 'ok'
