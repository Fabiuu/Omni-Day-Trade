# v22m (decisão registrada): exclusao DIAGNOSTICA de provedores da cadeia por
# env AI_PROVIDERS_EXCLUDE — SO smoke/medidor offline (rodadas A/B/C),
# NUNCA em producao. Testes NOVOS.
import sys
from types import SimpleNamespace

import pytest

import scripts.aceite_1_live_demo as runner


def _factory_com_env(monkeypatch, chain, exclude):
    recorded = {}

    class _KR:
        def get_password(self, service, username):
            recorded['args'] = (service, username)
            return 'test-key-not-real'

    win = SimpleNamespace(WinVaultKeyring=lambda: _KR())
    monkeypatch.setitem(sys.modules, 'keyring.backends.Windows', win)
    monkeypatch.setenv('AI_PROVIDERS_CHAIN', chain)
    if exclude is None:
        monkeypatch.delenv('AI_PROVIDERS_EXCLUDE', raising=False)
    else:
        monkeypatch.setenv('AI_PROVIDERS_EXCLUDE', exclude)
    monkeypatch.setenv('AI_LLM_USERNAMES', 'usr-nv')
    monkeypatch.setenv('AI_MODELS', 'modelo-nv')
    monkeypatch.setenv('AI_LLM_USERNAMES_GEMINI', 'usr-gm')
    monkeypatch.setenv('AI_MODELS_GEMINI', 'gemini-2.5-flash')
    monkeypatch.setenv('AI_LLM_USERNAMES_GROQ', 'usr-gq')
    monkeypatch.setenv('AI_MODELS_GROQ', 'openai/gpt-oss-120b')
    monkeypatch.setenv('AI_LLM_USERNAMES_OPENROUTER', 'usr-or')
    monkeypatch.setenv('AI_MODELS_OPENROUTER', 'deepseek/deepseek-chat-v3:free')
    args = SimpleNamespace(llm_service='svc-llm', llm_username='usr-nv',
                           llm_model='modelo-nv')
    return runner._real_llm_factory(args)


def test_sem_exclusao_cadeia_intacta(monkeypatch):
    client = _factory_com_env(monkeypatch,
                              'nvidia,gemini,groq,openrouter', None)
    # byte-identico ao legado: 4 provedores, 1 cliente cada
    assert len(client._clients) == 4


def test_rodada_a_sem_nvidia_responde_gemini_primeiro(monkeypatch):
    client = _factory_com_env(monkeypatch,
                              'nvidia,gemini,groq,openrouter', 'nvidia')
    assert len(client._clients) == 3
    assert client._clients[0].provider == 'gemini'


def test_rodada_b_sem_nvidia_e_gemini_responde_groq(monkeypatch):
    client = _factory_com_env(monkeypatch,
                              'nvidia,gemini,groq,openrouter',
                              'nvidia,gemini')
    assert [c.provider for c in client._clients] == ['groq', 'openrouter']


def test_rodada_c_so_openrouter(monkeypatch):
    client = _factory_com_env(monkeypatch,
                              'nvidia,gemini,groq,openrouter',
                              'nvidia,gemini,groq')
    assert [c.provider for c in client._clients] == ['openrouter']
    # rpm_limit 20 compartilhado do free tier preservado
    assert client._clients[0]._rpm_limit == 20


def test_excluir_tudo_falha_fechado(monkeypatch):
    with pytest.raises(ValueError):
        _factory_com_env(monkeypatch, 'nvidia', 'nvidia')
