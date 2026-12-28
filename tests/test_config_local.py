# v22x35.1 (decisão registrada): Configuracao Inicial do app local.
# Sem rede e sem Windows: _validar_token_deriv e windows_credential sao
# monkeypatchados. Regras pinadas: conta nao-DEMO recusada SEM gravar;
# 503 honesto fora do Windows/sem Deriv; token NUNCA vaza em resposta.
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import engine.api.config_local as cl
from engine.application import windows_credential as cred

TOKEN = 'AbC123tokenDemoXyZ'
LOGINID = 'VRTC1234567'


@pytest.fixture()
def app():
    a = FastAPI()
    cl.add_rotas(a, host='127.0.0.1')
    return a


@pytest.fixture()
def api(app):
    return TestClient(app)


def _auth_ok(token):
    assert token == TOKEN
    return {'loginid': LOGINID, 'moeda': 'USD'}


def test_status_sem_e_com_token(monkeypatch, api):
    monkeypatch.setattr(cred, 'ler_credencial', lambda alvo: None)
    assert api.get('/config/token-demo/status').json() == {
        'tem_token': False}
    monkeypatch.setattr(cred, 'ler_credencial', lambda alvo: TOKEN)
    assert api.get('/config/token-demo/status').json() == {
        'tem_token': True}


def test_status_fora_do_windows_503_honesto(monkeypatch, api):
    def quebra(alvo):
        raise RuntimeError('credential_manager_windows_only')
    monkeypatch.setattr(cred, 'ler_credencial', quebra)
    r = api.get('/config/token-demo/status')
    assert r.status_code == 503


def test_testar_conta_demo_ok_loginid_mascarado(monkeypatch, api):
    monkeypatch.setattr(cl, '_validar_token_deriv', _auth_ok)
    r = api.post('/config/token-demo/testar', json={'token': TOKEN})
    assert r.status_code == 200
    corpo = r.json()
    assert corpo['ok'] is True and corpo['conta'] == 'DEMO'
    assert corpo['moeda'] == 'USD'
    assert LOGINID not in str(corpo) and corpo['loginid'].startswith('VRTC')
    assert TOKEN not in r.text


def test_testar_conta_real_recusada(monkeypatch, api):
    def nao_demo(token):
        raise cl._ContaNaoDemo()
    monkeypatch.setattr(cl, '_validar_token_deriv', nao_demo)
    r = api.post('/config/token-demo/testar', json={'token': TOKEN})
    assert r.json() == {'ok': False, 'motivo': 'conta_nao_demo'}
    assert TOKEN not in r.text


def test_testar_falha_rede_503_sem_vazar_token(monkeypatch, api):
    def rede(token):
        raise RuntimeError('deriv_conexao_falhou')
    monkeypatch.setattr(cl, '_validar_token_deriv', rede)
    r = api.post('/config/token-demo/testar', json={'token': TOKEN})
    assert r.status_code == 503 and TOKEN not in r.text


def test_gravar_demo_grava_no_credential_manager(monkeypatch, api):
    gravado = {}
    monkeypatch.setattr(cl, '_validar_token_deriv', _auth_ok)
    monkeypatch.setattr(
        cred, 'gravar_credencial',
        lambda alvo, usuario, segredo: gravado.update(
            alvo=alvo, segredo=segredo) or True)
    r = api.post('/config/token-demo', json={'token': TOKEN})
    assert r.status_code == 200 and r.json() == {'ok': True}
    assert gravado['segredo'] == TOKEN
    assert gravado['alvo'] == cl._ALVO_CREDENCIAL
    assert TOKEN not in r.text


def test_gravar_conta_real_422_e_NAO_grava(monkeypatch, api):
    def nao_demo(token):
        raise cl._ContaNaoDemo()
    monkeypatch.setattr(cl, '_validar_token_deriv', nao_demo)
    monkeypatch.setattr(
        cred, 'gravar_credencial',
        lambda *a: pytest.fail('NAO pode gravar conta real'))
    r = api.post('/config/token-demo', json={'token': TOKEN})
    assert r.status_code == 422 and TOKEN not in r.text


def test_gravar_credencial_indisponivel_503(monkeypatch, api):
    monkeypatch.setattr(cl, '_validar_token_deriv', _auth_ok)
    def quebra(*a):
        raise RuntimeError('credential_manager_windows_only')
    monkeypatch.setattr(cred, 'gravar_credencial', quebra)
    r = api.post('/config/token-demo', json={'token': TOKEN})
    assert r.status_code == 503 and TOKEN not in r.text


def test_apagar_token_existia_e_ausente(monkeypatch, api):
    monkeypatch.setattr(cred, 'apagar_credencial', lambda alvo: True)
    assert api.delete('/config/token-demo').json() == {
        'ok': True, 'existia': True}
    monkeypatch.setattr(cred, 'apagar_credencial', lambda alvo: False)
    assert api.delete('/config/token-demo').json() == {
        'ok': True, 'existia': False}


def test_corpo_invalido_422(api):
    assert api.post('/config/token-demo',
                    json={'token': 'curto'}).status_code == 422
    assert api.post('/config/token-demo',
                    json={'token': 'com espaco no meio'}).status_code == 422
    assert api.post('/config/token-demo',
                    json={'outro': 1}).status_code == 422
    assert api.post('/config/token-demo',
                    content='nao-e-json').status_code == 422


def test_gating_ensaio_sem_env_fica_sem_as_rotas(monkeypatch):
    # Sem OMNIDAYT_CONFIG_LOCAL o servidor do ensaio fica intacto.
    monkeypatch.delenv('OMNIDAYT_CONFIG_LOCAL', raising=False)
    from engine.api.painel_readonly import create_app
    a = create_app()
    rotas = {getattr(r, 'path', '') for r in a.router.routes}
    assert '/config/token-demo/status' not in rotas
    monkeypatch.setenv('OMNIDAYT_CONFIG_LOCAL', '1')
    a2 = create_app()
    rotas2 = {getattr(r, 'path', '') for r in a2.router.routes}
    assert '/config/token-demo/status' in rotas2


TOKEN_PAT = 'pat_' + 'a' * 64


def _rest_fake(payload):
    class _Res:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, _n):
            return payload
    return lambda *a, **k: _Res()


_CONTAS_DEMO = (b'{"data":[{"account_id":"VRTC1234567",'
                b'"account_type":"demo","currency":"USD",'
                b'"status":"active"}]}')


def test_validar_token_deriv_recusa_conta_real(monkeypatch):
    # Prova de DEMO pela API nova (choose: demo/USD/active unica);
    # conta so real = recusa, nunca a forma do loginid.
    import urllib.request
    corpo = (b'{"data":[{"account_id":"CR999",'
             b'"account_type":"real","currency":"USD",'
             b'"status":"active"}]}')
    monkeypatch.setattr(urllib.request, 'urlopen', _rest_fake(corpo))
    with pytest.raises(cl._ContaNaoDemo):
        cl._validar_token_deriv(TOKEN_PAT)


def test_validar_token_deriv_recusa_moeda_errada_e_inativa(monkeypatch):
    # decisão registrada: cada risco recusa - demo com moeda != USD e
    # demo com status != active NUNCA validam (choose as exclui).
    import urllib.request
    corpo_eur = (b'{"data":[{"account_id":"VRTC1234567",'
                 b'"account_type":"demo","currency":"EUR",'
                 b'"status":"active"}]}')
    monkeypatch.setattr(urllib.request, 'urlopen', _rest_fake(corpo_eur))
    with pytest.raises(cl._ContaNaoDemo):
        cl._validar_token_deriv(TOKEN_PAT)
    corpo_inativa = (b'{"data":[{"account_id":"VRTC1234567",'
                     b'"account_type":"demo","currency":"USD",'
                     b'"status":"disabled"}]}')
    monkeypatch.setattr(urllib.request, 'urlopen',
                        _rest_fake(corpo_inativa))
    with pytest.raises(cl._ContaNaoDemo):
        cl._validar_token_deriv(TOKEN_PAT)


def test_validar_token_deriv_recusa_multiplas_demos(monkeypatch):
    # decisão registrada: mais de uma conta demo/USD/active = recusa
    # (choose exige unicidade; nunca escolhe arbitrario).
    import urllib.request
    corpo = (b'{"data":['
             b'{"account_id":"VRTC1111111","account_type":"demo",'
             b'"currency":"USD","status":"active"},'
             b'{"account_id":"VRTC2222222","account_type":"demo",'
             b'"currency":"USD","status":"active"}]}')
    monkeypatch.setattr(urllib.request, 'urlopen', _rest_fake(corpo))
    with pytest.raises(cl._ContaNaoDemo):
        cl._validar_token_deriv(TOKEN_PAT)


def test_validar_token_deriv_pin_vinculado_ao_account_id():
    # decisão registrada: o pin TEM que bater com o account_id da conta
    # demo - choose(expected) recusa divergencia e conflito de classe.
    from engine.data import deriv_demo_common as common
    dados = common.decode(_CONTAS_DEMO)
    assert common.choose(dados, 'VRTC1234567') == 'VRTC1234567'
    with pytest.raises(common.Stop):
        common.choose(dados, 'VRTC9999999')


def test_choose_com_pin_seleciona_entre_varias_contas():
    # decisão registrada: o pin SELECIONA a conta demo entre varias -
    # demos extras ou conta real na lista NAO recusam; recusa so pin
    # inexistente ou de tipo errado (conta real nao valida como demo).
    from engine.data import deriv_demo_common as common
    dados = common.decode(
        b'{"data":['
        b'{"account_id":"VRTC1111111","account_type":"demo",'
        b'"currency":"USD","status":"active"},'
        b'{"account_id":"VRTC2222222","account_type":"demo",'
        b'"currency":"USD","status":"active"},'
        b'{"account_id":"CR999","account_type":"real",'
        b'"currency":"USD","status":"active"}]}')
    assert common.choose(dados, 'VRTC2222222') == 'VRTC2222222'
    with pytest.raises(common.Stop):
        common.choose(dados, 'CR999')
    with pytest.raises(common.Stop):
        common.choose(dados, 'VRTC9999999')


def test_validar_token_deriv_aceita_virtual(monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, 'urlopen',
                        _rest_fake(_CONTAS_DEMO))
    assert cl._validar_token_deriv(TOKEN_PAT) == {
        'loginid': 'VRTC1234567', 'moeda': 'USD'}


def test_segredos_status_gravar_apagar(monkeypatch, api):
    # v22x36b-config (decisão registrada): cada segredo vai para alvo PROPRIO
    # no cofre; status NUNCA devolve o valor, so tem/nao-tem.
    cofre = {}
    monkeypatch.setattr(cred, 'ler_credencial',
                        lambda alvo: cofre.get(alvo))
    monkeypatch.setattr(cred, 'gravar_credencial',
                        lambda a, u, s: cofre.__setitem__(a, s))
    monkeypatch.setattr(cred, 'apagar_credencial',
                        lambda a: cofre.pop(a, None) is not None)
    r = api.get('/config/segredos/status')
    assert r.status_code == 200
    assert r.json() == {'token_demo': False, 'backup_senha': False,
                        'nvidia_key': False}
    segredo = 'x' * 13
    assert api.post('/config/segredos/backup-senha',
                    json={'segredo': segredo}).json() == {'ok': True}
    assert cofre['OmniDayTrade/BackupSenha'] == segredo
    assert segredo not in api.get('/config/segredos/status').text
    r = api.post('/config/segredos/nvidia-key',
                 json={'segredo': 'curto'})
    assert r.status_code == 422
    r = api.post('/config/segredos/nao-existe',
                 json={'segredo': 'x' * 9})
    assert r.status_code == 404
    assert api.delete('/config/segredos/backup-senha').json() == {
        'ok': True, 'existia': True}


def test_preferencias_ler_e_gravar(monkeypatch, api, tmp_path):
    # Prefs NUNCA sao segredos: arquivo JSON local atomico.
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
    assert api.get('/config/preferencias').json()[
        'retencao_dias'] == 30
    # lacuna primeiro uso: Finalizar com etapa obrigatoria pendente
    # e recusado sem gravar; com as etapas provadas, grava
    r = api.post('/config/preferencias',
                 json={'retencao_dias': 7, 'concluida': True})
    assert r.status_code == 422
    from engine.ops.setup_state import REQUIRED_STEPS, SetupState
    estado = SetupState(tmp_path / 'setup-state.json')
    for etapa in REQUIRED_STEPS:
        estado.mark(etapa, 'ok', proof='prova_teste', now=1)
    r = api.post('/config/preferencias',
                 json={'retencao_dias': 7, 'concluida': True})
    assert r.status_code == 200
    assert r.json()['preferencias']['retencao_dias'] == 7
    import json as _json
    gravado = _json.loads(
        (tmp_path / 'config-local.json').read_text(encoding='utf-8'))
    assert gravado['retencao_dias'] == 7 and gravado['concluida'] is True
    r = api.post('/config/preferencias', json={'retencao_dias': 0})
    assert r.status_code == 422


def test_validar_token_deriv_erro_deriv_e_rede(monkeypatch):
    import urllib.error
    import urllib.request

    def http_erro(*a, **k):
        raise urllib.error.HTTPError(
            'https://api.derivws.com', 401, 'Unauthorized', None, None)
    monkeypatch.setattr(urllib.request, 'urlopen', http_erro)
    with pytest.raises(RuntimeError):
        cl._validar_token_deriv(TOKEN_PAT)

    def rede(*a, **k):
        raise OSError('sem rota')
    monkeypatch.setattr(urllib.request, 'urlopen', rede)
    with pytest.raises(RuntimeError) as exc:
        cl._validar_token_deriv(TOKEN_PAT)
    assert TOKEN_PAT not in str(exc.value)


def test_validar_token_deriv_recusa_formato_nao_pat():
    # A API nova exige pat_ (o authorize antigo NAO e fallback).
    with pytest.raises(RuntimeError):
        cl._validar_token_deriv(TOKEN)
