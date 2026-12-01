# v22x4 (Driver 02:19): sink de invalid_response registra a rota REAL
# (provedor/modelo da tentativa), nao o modelo pedido pelo agente;
# rota Groq do pool com JSON mode + reasoning low + max_tokens 1024.
# Arquivo NOVO (testes antigos byte-identicos); convencao do test_v22m.
import argparse
import asyncio
import sys
import types

import scripts.aceite_1_live_demo as runner


def _cliente_conteudo(conteudo):
    class _C:
        api_key = 'x'

        async def complete(self, system, user, model):
            if isinstance(conteudo, Exception):
                raise conteudo
            return conteudo
    return _C()


def test_rotulo_rota_real_no_sucesso():
    fo = runner._FailoverLlmClient(
        [_cliente_conteudo('{"direction":"CALL","confidence":0.5,"rationale":"r"}')],
        ['gpt-oss-120b'], provider='groq')
    fo.route_providers = ['groq']
    out = asyncio.run(fo.complete('s', 'u', 'config-label'))
    assert 'CALL' in out
    assert fo.last_route_label == 'groq/gpt-oss-120b'


def test_rotulo_rota_real_no_invalid():
    # ValueError (corpo vazio/inesperado) passa intacto; o rotulo
    # registra a rota que PRODUZIU o corpo, nao o modelo pedido.
    fo = runner._FailoverLlmClient(
        [_cliente_conteudo(ValueError('resposta inesperada'))],
        ['gpt-oss-20b'], provider='groq')
    fo.route_providers = ['groq']
    try:
        asyncio.run(fo.complete('s', 'u', 'nvidia/nemotron-x'))
        raise AssertionError('devia ter levantado')
    except ValueError:
        pass
    assert fo.last_route_label == 'groq/gpt-oss-20b'


def test_rotulo_none_sem_tentativa():
    fo = runner._FailoverLlmClient([_cliente_conteudo('{}')], ['m'],
                                   provider='p')
    assert fo.last_route_label is None


def _stub_keyring(monkeypatch):
    mod_win = types.ModuleType('keyring.backends.Windows')

    class _KrFake:
        def get_password(self, service, username):
            return 'sk-teste-' + str(username)

    mod_win.WinVaultKeyring = _KrFake
    monkeypatch.setitem(sys.modules, 'keyring', types.ModuleType('keyring'))
    monkeypatch.setitem(sys.modules, 'keyring.backends',
                        types.ModuleType('keyring.backends'))
    monkeypatch.setitem(sys.modules, 'keyring.backends.Windows', mod_win)


def test_pool_groq_json_mode_reasoning_low_1024(monkeypatch):
    # Driver 02:19 (invalid-responses do DRY): rationale truncada e
    # content vazio com 512 - gpt-oss raciocina dentro do orcamento.
    _stub_keyring(monkeypatch)
    monkeypatch.setenv('AI_PROVIDERS_CHAIN', 'groq')
    monkeypatch.setenv('AI_LLM_USERNAMES_GROQ', 'groq-1')
    monkeypatch.setenv('AI_MODELS_GROQ', 'openai/gpt-oss-120b')
    for v in ('AI_LLM_USERNAMES', 'AI_MODELS', 'AI_API_BASE_URL'):
        monkeypatch.delenv(v, raising=False)
    args = argparse.Namespace(llm_service='lsvc', llm_username='u0',
                              llm_model='nvidia/ultra-x')
    fo = runner._real_llm_factory(args)
    assert len(fo._clients) == 1
    c = fo._clients[0]
    assert c._json_response_format is True
    assert c._reasoning_effort == 'low'
    assert c._max_tokens == 1024
    assert c._cache_enabled is False
    assert fo.route_providers == ['groq']
