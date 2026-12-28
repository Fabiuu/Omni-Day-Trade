# Lacunas do primeiro uso (auditoria da release): Finalizar nao grava
# concluida com etapa obrigatoria pendente; chave LLM so grava com
# prova no provedor; guias Deriv/Drive/relay sem instrucao defasada.
# Sem rede: urlopen e windows_credential monkeypatchados.
import json
import pathlib
import urllib.error
import urllib.request

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import engine.api.config_local as cl
from engine.application import windows_credential as cred
from engine.ops.setup_state import REQUIRED_STEPS, SetupState

RAIZ = pathlib.Path(__file__).resolve().parents[1]
CHAVE = 'chave-teste-123456'


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
    app = FastAPI()
    cl.add_rotas(app, host='127.0.0.1')
    return TestClient(app)


def _marcar_todas_ok(tmp_path):
    estado = SetupState(tmp_path / 'setup-state.json')
    for etapa in REQUIRED_STEPS:
        estado.mark(etapa, 'ok', proof='prova_teste', now=1)


# -- 1) Finalizar com obrigatorias pendentes -------------------------

def test_finalizar_recusa_com_pendentes(api, tmp_path):
    r = api.post('/config/preferencias', json={'concluida': True})
    assert r.status_code == 422
    assert 'etapas_obrigatorias_pendentes' in r.text
    for etapa in REQUIRED_STEPS:
        assert etapa in r.text
    gravado = tmp_path / 'config-local.json'
    assert not gravado.exists() or json.loads(
        gravado.read_text(encoding='utf-8'))['concluida'] is False


def test_finalizar_aceita_com_obrigatorias_ok(api, tmp_path):
    _marcar_todas_ok(tmp_path)
    r = api.post('/config/preferencias',
                 json={'concluida': True, 'retencao_dias': 7})
    assert r.status_code == 200
    assert r.json()['preferencias']['concluida'] is True


def test_preferencia_comum_nao_e_bloqueada_por_pendentes(api):
    r = api.post('/config/preferencias', json={'retencao_dias': 7})
    assert r.status_code == 200


# -- 2) Validacao da chave LLM ---------------------------------------

class _Resposta:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return b'{}'


def test_chave_llm_valida_grava_e_marca(api, tmp_path, monkeypatch):
    cofre = {}
    monkeypatch.setattr(cred, 'gravar_credencial',
                        lambda a, u, s: cofre.__setitem__(a, s))
    vistos = {}

    def urlopen(req, timeout=None):
        vistos['url'] = req.full_url
        vistos['auth'] = req.headers.get('Authorization')
        return _Resposta()

    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)
    r = api.post('/config/segredos/llm-groq', json={'segredo': CHAVE})
    assert r.status_code == 200 and CHAVE not in r.text
    assert vistos['url'] == 'https://api.groq.com/openai/v1/models'
    assert vistos['auth'] == 'Bearer ' + CHAVE
    etapa = SetupState(tmp_path / 'setup-state.json').status()['api_keys']
    assert etapa['status'] == 'ok'
    assert etapa['proof'] == 'chave_llm_validada_provedor'


@pytest.mark.parametrize('codigo', [401, 403])
def test_chave_llm_recusada_nao_grava_nem_marca(
        api, tmp_path, monkeypatch, codigo):
    monkeypatch.setattr(
        cred, 'gravar_credencial',
        lambda *a: pytest.fail('chave recusada nao pode gravar'))

    def urlopen(req, timeout=None):
        raise urllib.error.HTTPError(
            req.full_url, codigo, 'recusada', None, None)

    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)
    r = api.post('/config/segredos/nvidia-key', json={'segredo': CHAVE})
    assert r.status_code == 422 and CHAVE not in r.text
    etapa = SetupState(tmp_path / 'setup-state.json').status()['api_keys']
    assert etapa['status'] == 'pendente'


def test_provedor_llm_fora_do_ar_503_sem_gravar(api, monkeypatch):
    monkeypatch.setattr(
        cred, 'gravar_credencial',
        lambda *a: pytest.fail('sem prova nao pode gravar'))

    def urlopen(req, timeout=None):
        raise OSError('sem rota')

    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)
    r = api.post('/config/segredos/llm-openrouter',
                 json={'segredo': CHAVE})
    assert r.status_code == 503 and CHAVE not in r.text


def test_todos_provedores_tem_url_de_validacao_https():
    assert set(cl._URL_VALIDACAO_LLM) == set(cl._NOMES_CHAVE_LLM)
    for url in cl._URL_VALIDACAO_LLM.values():
        assert url.startswith('https://')


def test_segredo_nao_llm_nao_valida_em_provedor(api, monkeypatch):
    monkeypatch.setattr(cred, 'gravar_credencial', lambda *a: True)
    monkeypatch.setattr(
        urllib.request, 'urlopen',
        lambda *a, **k: pytest.fail('nao pode chamar provedor'))
    r = api.post('/config/segredos/callmebot-key',
                 json={'segredo': CHAVE})
    assert r.status_code == 200


# -- 3) Guias atualizados --------------------------------------------

def test_guia_drive_sem_arquivo_em_disco():
    texto = (RAIZ / 'docs/CONFIG-DRIVE-OAUTH.md').read_text(
        encoding='utf-8')
    assert 'drive_credentials.json' not in texto
    assert 'drive_token.json' not in texto
    assert 'cofre do Windows' in texto
    assert 'usuário de teste' in texto.replace('*', '')
    assert 'drive.file' in texto


def test_guia_relay_service_role_e_kinds_completos():
    texto = (RAIZ / 'docs/relay-supabase-setup.md').read_text(
        encoding='utf-8')
    for kind in ('stop', 'resume', 'pause', 'unpause', 'set_stake',
                 'set_limite_diario', 'set_limite_sessao', 'backtest'):
        assert "'%s'" % kind in texto
    assert 'service_role' in texto
    assert 'PANEL_OWNER_EMAIL' in texto
    assert 'supabase/migrations' in texto


def test_guia_deriv_token_pat_e_cofre():
    texto = (RAIZ / 'docs/GUIA_USUARIO_DEMO.md').read_text(
        encoding='utf-8')
    assert 'pat_' in texto
    assert 'cofre do Windows' in texto
    assert 'config.json' not in texto


def test_card_relay_nao_pede_anon_key():
    texto = (RAIZ / 'web/app/config/config-extras.tsx').read_text(
        encoding='utf-8')
    assert 'anon key' not in texto
    assert 'service_role' in texto
    assert 'drive_credentials.json' not in texto
