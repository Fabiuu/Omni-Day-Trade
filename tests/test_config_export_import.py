"""Exportar/Importar configuracao: cofre so cifrado com senha.

Segredos ficticios; prova round-trip, senha errada falha fechada,
arquivo sem segredo em claro, prefs sem senha, rotas sem vazar valor.
"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import engine.api.config_local as cl
from engine.application import windows_credential as cred
from engine.ops import config_export

SEGREDO = 'chave-ficticia-de-teste-123456'
SENHA = 'senha-de-export-ficticia'


def test_round_trip_com_cofre_cifrado():
    arquivo = config_export.exportar(
        {'idioma': 'en', 'regra20_sombra_confianca_fraca': False},
        {'llm-groq': SEGREDO}, SENHA)
    assert SEGREDO.encode() not in arquivo
    assert SENHA.encode() not in arquivo
    prefs, segredos = config_export.importar(arquivo, SENHA)
    assert prefs['idioma'] == 'en'
    assert segredos == {'llm-groq': SEGREDO}


def test_cofre_sem_senha_recusado():
    with pytest.raises(config_export.ExportImportError):
        config_export.exportar({}, {'llm-groq': SEGREDO}, None)
    with pytest.raises(config_export.ExportImportError):
        config_export.exportar({}, {'llm-groq': SEGREDO}, 'curta')


def test_senha_errada_e_adulteracao_falham_fechado():
    arquivo = config_export.exportar({}, {'llm-groq': SEGREDO}, SENHA)
    with pytest.raises(config_export.ExportImportError):
        config_export.importar(arquivo, 'outra-senha-ficticia')
    with pytest.raises(config_export.ExportImportError):
        config_export.importar(arquivo, None)
    dados = json.loads(arquivo)
    ct = bytearray(__import__('base64').b64decode(
        dados['cofre']['ct_b64']))
    ct[0] ^= 1
    dados['cofre']['ct_b64'] = __import__('base64').b64encode(
        bytes(ct)).decode()
    with pytest.raises(config_export.ExportImportError):
        config_export.importar(json.dumps(dados).encode(), SENHA)


def test_so_preferencias_sem_senha():
    arquivo = config_export.exportar({'idioma': 'es'}, None, None)
    prefs, segredos = config_export.importar(arquivo, None)
    assert prefs == {'idioma': 'es'} and segredos == {}


@pytest.fixture()
def api(monkeypatch, tmp_path):
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
    cofre = {'groq-1@OmniDayTrade/LLM': SEGREDO}
    monkeypatch.setattr(cred, 'ler_credencial', cofre.get)
    monkeypatch.setattr(
        cred, 'gravar_credencial',
        lambda alvo, usuario, valor: cofre.__setitem__(alvo, valor))
    app = FastAPI()
    cl.add_rotas(app, host='127.0.0.1')
    return TestClient(app), cofre


def test_rotas_export_import_sem_vazar(api):
    client, cofre = api
    # Cofre sem senha: recusado.
    r = client.post('/config/exportar', json={'incluir_cofre': True})
    assert r.status_code == 422 and SEGREDO not in r.text
    # Com senha: arquivo cifrado, sem segredo em claro.
    r = client.post('/config/exportar',
                    json={'incluir_cofre': True, 'senha': SENHA})
    assert r.status_code == 200 and SEGREDO not in r.text
    arquivo = r.text
    # Senha errada no import: nada gravado.
    cofre.clear()
    r = client.post('/config/importar', json={
        'arquivo': arquivo, 'senha': 'outra-senha-ficticia'})
    assert r.status_code == 422 and cofre == {}
    # Senha certa: restaura no cofre (PC novo simulado).
    r = client.post('/config/importar',
                    json={'arquivo': arquivo, 'senha': SENHA})
    assert r.status_code == 200 and SEGREDO not in r.text
    assert r.json()['segredos_importados'] == ['llm-groq']
    assert cofre == {'groq-1@OmniDayTrade/LLM': SEGREDO}
    # So preferencias: sem senha, sem segredo.
    r = client.post('/config/exportar', json={'incluir_cofre': False})
    assert r.status_code == 200 and SEGREDO not in r.text
    assert json.loads(r.text)['cofre'] is None
