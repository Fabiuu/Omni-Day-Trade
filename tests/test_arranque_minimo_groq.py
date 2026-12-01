"""Arranque minimo: so a chave Groq no cofre (fake), resto sem chave."""
import argparse
import importlib
import sys
import types

import pytest

runner = importlib.import_module('scripts.aceite_1_live_demo')


def _cofre_fake(monkeypatch, presentes):
    mod_win = types.ModuleType('keyring.backends.Windows')

    class _Kr:
        def get_password(self, service, username):
            return presentes.get(username)

    mod_win.WinVaultKeyring = _Kr
    monkeypatch.setitem(sys.modules, 'keyring', types.ModuleType('keyring'))
    monkeypatch.setitem(sys.modules, 'keyring.backends',
                        types.ModuleType('keyring.backends'))
    monkeypatch.setitem(sys.modules, 'keyring.backends.Windows', mod_win)


def _env(monkeypatch, **kw):
    for k in ('AI_LLM_USERNAMES', 'AI_MODELS', 'AI_PROVIDERS_EXCLUDE',
              'AI_LLM_USERNAMES_GROQ', 'AI_MODELS_GROQ',
              'AI_LLM_USERNAMES_OPENROUTER', 'AI_MODELS_OPENROUTER',
              'AI_LLM_USERNAMES_GEMINI', 'AI_MODELS_GEMINI'):
        monkeypatch.delenv(k, raising=False)
    for k, v in kw.items():
        monkeypatch.setenv(k, v)


ARGS = argparse.Namespace(llm_service='svc', llm_username='u0',
                          llm_model='m0')


def test_so_groq_com_chave_nvidia_entra_sem_chave(monkeypatch):
    _cofre_fake(monkeypatch, {'groq-1': 'chave-sentinela-groq'})
    _env(monkeypatch, AI_PROVIDERS_CHAIN='groq,openrouter,gemini,nvidia',
         AI_LLM_USERNAMES_GROQ='groq-1',
         AI_MODELS_GROQ='openai/gpt-oss-120b,openai/gpt-oss-20b')
    cli = runner._real_llm_factory(ARGS)
    # nvidia nunca e podada: cai no legado (--llm-username/--llm-model).
    # Sem chave no cofre ela entra com api_key vazia (rota sem credencial).
    assert cli.route_providers == ['groq', 'nvidia']
    tem = {p: bool(c.api_key) for p, c in zip(cli.route_providers,
                                              cli._clients)}
    assert tem == {'groq': True, 'nvidia': False}


def test_pool_completo_sem_chaves_dos_opcionais_nao_levanta(monkeypatch):
    """Pool padrao do supervisor (groq + opcionais), cofre so com Groq:
    a factory nao levanta; rotas sem chave ficam com api_key vazia."""
    _cofre_fake(monkeypatch, {'groq-1': 'chave-sentinela-groq'})
    _env(monkeypatch, AI_PROVIDERS_CHAIN='groq,gemini,openrouter',
         AI_LLM_USERNAMES_GROQ='groq-1',
         AI_MODELS_GROQ='openai/gpt-oss-120b',
         AI_LLM_USERNAMES_GEMINI='gemini-1,gemini-2',
         AI_MODELS_GEMINI='gemini-x',
         AI_LLM_USERNAMES_OPENROUTER='openrouter-1',
         AI_MODELS_OPENROUTER='or-x')
    cli = runner._real_llm_factory(ARGS)
    chaves = {}
    for prov, c in zip(cli.route_providers, cli._clients):
        chaves.setdefault(prov, []).append(bool(c.api_key))
    assert chaves['groq'] == [True]
    assert chaves['gemini'] == [False, False]
    assert chaves['openrouter'] == [False]


def test_sem_nenhum_provedor_configurado_falha_fechado(monkeypatch):
    _cofre_fake(monkeypatch, {})
    _env(monkeypatch, AI_PROVIDERS_CHAIN='groq,openrouter')
    with pytest.raises(ValueError):
        runner._real_llm_factory(ARGS)
