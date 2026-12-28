"""Bugs 10 e 11 (v1.1.1 em campo).

Bug 10: serie de candles descontinua (gap de horas/dias com o motor
parado) era publicada inteira e o grafico, espacado por indice,
misturava velas velhas com as novas como serie continua. Correcao:
so o ultimo trecho contiguo M15 (diff de epoch == 900) sai do
launcher, do validador do relay e do adaptador web.

Bug 11: backup Drive/onboarding inconsistentes. Etapas
deriv_demo/api_keys/google nunca eram marcadas (pendentes para
sempre, mesmo com concluida=true); o rodape dizia Drive nao
conectado sem o marcador mesmo com token OAuth no cofre; e a tela
Deriv dizia nao conectado quando o token legado estava so no alvo
composto do keyring (usuario@servico), o mesmo que o runner le com
o relay DEMO autenticado.
"""
import json
import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import engine.api.config_local as cl
from engine.application import windows_credential as cred
from engine.ops.backup_status import drive_estado
from engine.ops.setup_state import SetupState

TOKEN = 'pat_' + 'a' * 64


def _cfg(tmp_path, db_path):
    from scripts.launcher_demo_continuo import ConfigContinuo
    (tmp_path / 'work').mkdir(exist_ok=True)
    return ConfigContinuo(
        runner_root=str(tmp_path), runner_commit='a' * 40,
        work_root=str(tmp_path / 'work'), db_path=str(db_path),
        evidence_path=str(tmp_path / 'ev.json'), pin='VRTC0000001',
        symbols=('frxEURUSD',))


def test_bug10_launcher_so_trecho_contiguo(tmp_path):
    from scripts.launcher_demo_continuo import _le_candles_dia
    db = tmp_path / 'db.sqlite'
    conn = sqlite3.connect(str(db))
    conn.executescript(
        "CREATE TABLE candles(symbol TEXT, granularity_s INTEGER,"
        " epoch INTEGER, open REAL, high REAL, low REAL, close REAL);"
        "CREATE TABLE order_intents(state TEXT, settle_profit TEXT,"
        " settle_epoch INTEGER);")
    # velas de dias atras + gap de horas + trecho novo contiguo
    base = 1795000000
    epochs = [base, base + 900, base + 900 + 3 * 86400,
              base + 900 + 3 * 86400 + 900]
    for e in epochs:
        conn.execute("INSERT INTO candles VALUES"
                     " ('frxEURUSD',900,?,1.1,1.2,1.0,1.15)", (e,))
    conn.commit()
    conn.close()
    candles, _stats = _le_candles_dia(
        _cfg(tmp_path, db), agora=lambda: float(epochs[-1] + 900))
    assert [c[0] for c in candles['frxEURUSD']] == epochs[2:]


def test_bug10_relay_valida_so_trecho_contiguo():
    from engine.application.forex_demo_relay import _valida_candles
    serie = [[1000, 1.1, 1.2, 1.0, 1.15],
             [1900, 1.1, 1.2, 1.0, 1.15],
             [1900 + 7200, 1.1, 1.2, 1.0, 1.15],
             [1900 + 8100, 1.1, 1.2, 1.0, 1.15]]
    out = _valida_candles({'frxEURUSD': serie})
    assert [c[0] for c in out['frxEURUSD']] == [9100, 10000]
    assert _valida_candles({'frxEURUSD': []}) == {'frxEURUSD': []}


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
    app = FastAPI()
    cl.add_rotas(app, host='127.0.0.1')
    return TestClient(app)


def _etapas(tmp_path):
    return SetupState(tmp_path / 'setup-state.json').status()


def test_bug11_gravar_token_marca_deriv_demo(api, tmp_path, monkeypatch):
    monkeypatch.setattr(
        cl, '_validar_token_deriv',
        lambda token: {'loginid': 'VRTC0000001', 'moeda': 'USD'})
    monkeypatch.setattr(cred, 'gravar_credencial',
                        lambda alvo, usuario, segredo: True)
    assert _etapas(tmp_path)['deriv_demo']['status'] == 'pendente'
    r = api.post('/config/token-demo', json={'token': TOKEN})
    assert r.status_code == 200
    etapa = _etapas(tmp_path)['deriv_demo']
    assert etapa['status'] == 'ok'
    assert etapa['proof'] == 'conta_demo_validada_config'


def test_bug11_chave_llm_marca_api_keys(api, tmp_path, monkeypatch):
    monkeypatch.setattr(cred, 'gravar_credencial',
                        lambda alvo, usuario, segredo: True)
    # lacuna primeiro uso: chave so marca com prova no provedor
    monkeypatch.setattr(cl, '_validar_chave_llm', lambda nome, chave: None)
    r = api.post('/config/segredos/nvidia-key',
                 json={'segredo': 'chave-teste-123'})
    assert r.status_code == 200
    assert _etapas(tmp_path)['api_keys']['status'] == 'ok'
    # segredo que nao e chave LLM nao marca a etapa
    r = api.post('/config/segredos/callmebot-key',
                 json={'segredo': 'chave-teste-123'})
    assert r.status_code == 200


def test_bug11_autorizar_drive_marca_google_e_marcador(
        api, tmp_path, monkeypatch):
    from engine.application import drive_oauth
    monkeypatch.setattr(drive_oauth, 'autorizar_drive',
                        lambda: {'ok': True})
    r = api.post('/config/drive/autorizar')
    assert r.status_code == 200 and r.json()['ok'] is True
    assert _etapas(tmp_path)['google']['status'] == 'ok'
    assert json.loads(
        (tmp_path / 'drive-conectado.json').read_text()) == {
            'conectado': True}


def test_bug11_status_deriv_aceita_alvo_composto(api, monkeypatch):
    # token legado so no alvo composto do keyring (runner/relay leem
    # esse); a tela nao pode dizer nao conectado.
    monkeypatch.setattr(
        cred, 'ler_credencial',
        lambda alvo: TOKEN if alvo == cl._ALVO_CREDENCIAL_COMPOSTO
        else None)
    assert api.get('/config/token-demo/status').json() == {
        'tem_token': True}
    monkeypatch.setattr(cred, 'ler_credencial', lambda alvo: None)
    assert api.get('/config/token-demo/status').json() == {
        'tem_token': False}


def test_bug11_bootstrap_le_alvo_composto(monkeypatch):
    from engine.application import omni_app_bootstrap as boot
    monkeypatch.setattr(
        cred, 'ler_credencial',
        lambda alvo: TOKEN if alvo == 'deriv-demo@' + boot.ALVO_TOKEN
        else None)
    assert boot._ler_token(boot.ALVO_TOKEN) == TOKEN


def test_bug11_drive_estado_token_no_cofre_sem_marcador(
        tmp_path, monkeypatch):
    from engine.application import drive_oauth
    monkeypatch.setattr(drive_oauth, 'tem_token', lambda: True)
    assert drive_estado(tmp_path) == 'conectado'
    monkeypatch.setattr(drive_oauth, 'tem_token', lambda: False)
    assert drive_estado(tmp_path) == 'nao_conectado'


def test_bug11_status_expoe_pendentes_com_concluida(
        tmp_path, monkeypatch):
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
    monkeypatch.delenv('OMNIDAYT_CONFIG_LOCAL', raising=False)
    monkeypatch.delenv('OMNIDAYT_DB', raising=False)
    monkeypatch.delenv('OMNIDAYT_PAINEL_ESTATICO_DIR', raising=False)
    monkeypatch.setattr(
        cred, 'ler_credencial',
        lambda alvo: TOKEN if '@' in alvo else None)
    (tmp_path / 'config-local.json').write_text(
        json.dumps({'concluida': True}), encoding='utf-8')
    from engine.api.painel_readonly import create_app
    j = TestClient(create_app()).get(
        '/config/primeiro-uso/status').json()
    assert j['concluida'] is True
    assert j['pronto'] is False
    assert set(j['etapas_pendentes']) == {
        'deriv_demo', 'api_keys', 'backup_recovery', 'termos_cboe'}
    # sinal do token enxerga o alvo composto legado
    assert j['sinais']['token_demo_no_cofre'] is True
