# update1 (decisão registrada): wizard completo em PC limpo - labels LLM fixas
# por maquina (servico 'OmniDayTrade/LLM', NUNCA labels da maquina de
# build), chaves do pool LLM + trio do relay + CallMeBot no cofre via
# Configuracao Inicial. Sem rede/Windows: cofre monkeypatchado.
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import engine.api.config_local as cl
from engine.application import omni_app_bootstrap as boot
from engine.application import windows_credential as cred

TOKEN = 'AbC123tokenDemoXyZ'
LOGINID = 'VRTC1234567'
COMMIT = '9' * 40


def _ler_ok(alvo):
    assert alvo == boot.ALVO_TOKEN
    return TOKEN


def _val_ok(token):
    return {'loginid': LOGINID, 'moeda': 'USD'}


@pytest.fixture()
def instalacao(tmp_path):
    (tmp_path / 'app' / 'scripts').mkdir(parents=True)
    (tmp_path / 'app' / 'ops' / 'painel').mkdir(parents=True)
    (tmp_path / 'work').mkdir()
    (tmp_path / 'data').mkdir()
    (tmp_path / 'evidence').mkdir()
    (tmp_path / 'evidence' / 'dry-evidence.json').write_text('{}')
    (tmp_path / 'COMMIT').write_text(COMMIT)
    return tmp_path


@pytest.fixture()
def api():
    a = FastAPI()
    cl.add_rotas(a, host='127.0.0.1')
    return TestClient(a)


def test_servico_fixo_tem_prioridade_sobre_env_e_arquivo(
        monkeypatch, instalacao):
    # PC limpo pos-wizard: chave do pool no servico fixo -> labels fixas,
    # mesmo com env e llm-labels.json de build presentes.
    (instalacao / 'llm-labels.json').write_text(
        '{"llm_service": "svc-build", "llm_username": "usr-build"}')
    # a chave do pool e de um provedor FREE VIVO (groq-1 saiu do pool:
    # morto para inferencia e removido, ordem expressa do dono)
    monkeypatch.setattr(
        cred, 'ler_credencial',
        lambda alvo: ('k' * 20 if alvo == 'nvidia-1@OmniDayTrade/LLM'
                      else None))
    plano = boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                              env={'ODT_CFG_LLM_SERVICE': 'svc-env',
                                   'ODT_CFG_LLM_USERNAME': 'usr-env'})
    i = plano['motor'].index('--llm-service')
    assert plano['motor'][i + 1] == 'OmniDayTrade/LLM'
    j = plano['motor'].index('--llm-username')
    assert plano['motor'][j + 1] == 'nvidia-1'


def test_sem_chave_fixa_cai_para_env_legado(monkeypatch, instalacao):
    # PC do dono hoje: nada no servico fixo -> env/arquivo de sempre.
    # Contrato novo (ordem expressa do dono): o label da env so vale
    # com credencial VIVA no CM; sem ela, falha fechada.
    monkeypatch.setattr(
        cred, 'ler_credencial',
        lambda alvo: ('k' * 20 if alvo == 'usr-env@svc-env' else None))
    plano = boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                              env={'ODT_CFG_LLM_SERVICE': 'svc-env',
                                   'ODT_CFG_LLM_USERNAME': 'usr-env'})
    i = plano['motor'].index('--llm-service')
    assert plano['motor'][i + 1] == 'svc-env'


def test_cofre_indisponivel_cai_para_arquivo_legado(
        monkeypatch, instalacao):
    (instalacao / 'llm-labels.json').write_text(
        '{"llm_service": "svc-arq", "llm_username": "usr-arq"}')

    def quebra(alvo):
        raise RuntimeError('fora_do_windows')

    monkeypatch.setattr(cred, 'ler_credencial', quebra)
    plano = boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                              env={})
    i = plano['motor'].index('--llm-service')
    assert plano['motor'][i + 1] == 'svc-arq'


def test_wizard_grava_pool_llm_relay_e_callmebot(monkeypatch, api):
    cofre = {}
    monkeypatch.setattr(cred, 'ler_credencial',
                        lambda alvo: cofre.get(alvo))
    monkeypatch.setattr(cred, 'gravar_credencial',
                        lambda a, u, s: cofre.__setitem__(a, s))
    # lacuna primeiro uso: chave LLM valida no provedor antes de
    # gravar; aqui a prova e mockada (sem rede)
    monkeypatch.setattr(cl, '_validar_chave_llm', lambda nome, chave: None)
    casos = {
        'llm-groq': ('groq-1@OmniDayTrade/LLM', 'groq-1'),
        'llm-gemini': ('gemini-1@OmniDayTrade/LLM', 'gemini-1'),
        'llm-gemini2': ('gemini-2@OmniDayTrade/LLM', 'gemini-2'),
        'llm-openrouter': ('openrouter-1@OmniDayTrade/LLM', 'openrouter-1'),
        'relay-url': ('supabase_url@ODT_CFG_RELAY', 'supabase_url'),
        'relay-key': ('supabase_key@ODT_CFG_RELAY', 'supabase_key'),
        'relay-hmac': ('hmac_secret@ODT_CFG_RELAY', 'hmac_secret'),
        'callmebot-key': ('whatsapp@OmniDayTrade/CallMeBot', 'whatsapp'),
    }
    for nome, (alvo, _usuario) in casos.items():
        r = api.post('/config/segredos/' + nome,
                     json={'segredo': 'x' * 20})
        assert r.status_code == 200, nome
        assert cofre[alvo] == 'x' * 20, nome
    st = api.get('/config/segredos/status-completo').json()
    for nome in casos:
        assert st[nome.replace('-', '_')] is True, nome
    assert st['token_demo'] is False and st['backup_senha'] is False
    # nvidia-key nova grava no servico fixo (nao no alvo antigo)
    assert api.post('/config/segredos/nvidia-key',
                    json={'segredo': 'y' * 20}).status_code == 200
    assert cofre['nvidia-1@OmniDayTrade/LLM'] == 'y' * 20
    # valor NUNCA no status
    assert 'x' * 20 not in api.get(
        '/config/segredos/status-completo').text


def test_pref_telefone_callmebot(monkeypatch, api, tmp_path):
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
    r = api.post('/config/preferencias',
                 json={'callmebot_phone': '+15557654321'})
    assert r.status_code == 200
    assert r.json()['preferencias'][
        'callmebot_phone'] == '+15557654321'
    assert api.get('/config/preferencias').json()[
        'callmebot_phone'] == '+15557654321'
