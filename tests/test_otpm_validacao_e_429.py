"""Pacote 5 (decisão registrada): OTPM por modelo. Valida max_tokens ANTES do
POST e trata o 429 de OTPM como parametrizacao errada (sem retry)."""
import asyncio

import httpx
import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents import llm as L

CORPO_OTPM = {'error': {'message': (
    'Request too large for model `qwen/qwen3.8-27b` on output tokens per '
    'minute (OTPM): Limit 1000, Requested 1024.')}}


class _FakeResp:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body or {}
        self.text = str(self._body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            req = httpx.Request('POST', 'http://x.test')
            raise httpx.HTTPStatusError(
                'e', request=req,
                response=httpx.Response(self.status_code, request=req))


def _patch_httpx(monkeypatch, respostas, posts):
    class _AC:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            posts.append(k.get('json'))
            return respostas.pop(0)
    monkeypatch.setattr(L.httpx, 'AsyncClient', _AC)


def _cliente(max_tokens):
    return L.HttpLlmClient(provider='groq', api_key='k' * 10,
                           max_tokens=max_tokens, cache_enabled=False)


def test_max_tokens_acima_do_otpm_recusa_sem_post(monkeypatch):
    posts = []
    _patch_httpx(monkeypatch, [], posts)
    c = _cliente(1024)
    with pytest.raises(L.MaxTokensAcimaOtpm) as ei:
        asyncio.run(c.complete('s', 'u', 'qwen/qwen3.8-27b'))
    assert (ei.value.pedido, ei.value.limite) == (1024, 1000)
    assert posts == []
    assert not isinstance(ei.value, ValueError)


def test_max_tokens_no_limite_ou_modelo_desconhecido_segue(monkeypatch):
    ok = {'choices': [{'message': {'content': 'x'}}]}
    posts = []
    _patch_httpx(monkeypatch, [_FakeResp(200, ok), _FakeResp(200, ok),
                               _FakeResp(200, ok)], posts)
    assert asyncio.run(_cliente(1000).complete('s', 'u', 'qwen/qwen3.8-27b')) == 'x'
    assert asyncio.run(_cliente(400).complete('s', 'u', 'qwen/qwen3.8-27b')) == 'x'
    # gpt-oss: piso medido 2048 (1 amostra)
    assert asyncio.run(_cliente(1024).complete('s', 'u', 'openai/gpt-oss-20b')) == 'x'
    assert len(posts) == 3


def test_classifica_429_otpm():
    assert L.eh_429_otpm('... (OTPM): Limit 1000, Requested 1024')
    assert L.eh_429_otpm('on output tokens per minute')
    assert not L.eh_429_otpm('Rate limit reached on tokens per minute (TPM)')
    assert not L.eh_429_otpm(None)


def test_cliente_marca_429_otpm_e_nao_marca_429_comum(monkeypatch):
    posts = []
    _patch_httpx(monkeypatch, [_FakeResp(429, CORPO_OTPM),
                               _FakeResp(429, {'error': {'message': 'TPM'}})],
                 posts)
    c = _cliente(400)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(c.complete('s', 'u', 'x/y'))
    assert c._last_429_otpm is True
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(c.complete('s', 'u', 'x/y'))
    assert c._last_429_otpm is False


def _http_exc(status):
    req = httpx.Request('POST', 'http://p.test')
    return httpx.HTTPStatusError('e', request=req,
                                 response=httpx.Response(status, request=req))


class _Inner:
    def __init__(self, passos, otpm=False):
        self.passos = list(passos)
        self.calls = 0
        self._last_429_otpm = otpm

    async def complete(self, system, user, model):
        self.calls += 1
        p = self.passos.pop(0) if self.passos else 'ok'
        if isinstance(p, Exception):
            raise p
        return '{"direction":"CALL","confidence":0.5,"rationale":"x"}'


def test_failover_429_otpm_sem_retry_sem_cooldown_vai_ao_vizinho():
    k1 = _Inner([_http_exc(429)] * 3, otpm=True)
    k2 = _Inner(['ok'])
    sleeps = []
    c = runner._FailoverLlmClient(
        [k1, k2], ['m1'], provider='groq',
        sleep=lambda s: sleeps.append(s) or asyncio.sleep(0),
        cooldown_429_s=(30.0, 60.0))
    out = asyncio.run(c.complete('s', 'u', 'm1'))
    assert 'CALL' in out
    assert k1.calls == 1 and k2.calls == 1 and sleeps == []
    assert c._exhausted == set() and c.cooldowns_429 == 0
    assert c.otpm_recusas == 1


def test_failover_429_comum_sem_retry_com_vizinho_e_cooldown():
    k1 = _Inner([_http_exc(429)] * 3, otpm=False)
    k2 = _Inner(['ok'])
    c = runner._FailoverLlmClient(
        [k1, k2], ['m1'], provider='groq',
        sleep=lambda s: asyncio.sleep(0), cooldown_429_s=(30.0, 60.0))
    asyncio.run(c.complete('s', 'u', 'm1'))
    # bug 18: com vizinho elegivel, 429 troca sem retry
    assert k1.calls == 1 and (0, 'm1') in c._exhausted
    assert c.cooldowns_429 == 1


def test_failover_trata_max_tokens_acima_do_otpm_como_rota_indisponivel():
    k1 = _Inner([L.MaxTokensAcimaOtpm('qwen/qwen3.8-27b', 1024, 1000)])
    k2 = _Inner(['ok'])
    c = runner._FailoverLlmClient([k1, k2], ['m1'], provider='groq',
                                  sleep=lambda s: asyncio.sleep(0))
    out = asyncio.run(c.complete('s', 'u', 'm1'))
    assert 'CALL' in out and k1.calls == 1 and k2.calls == 1


def test_teto_por_modelo_e_padrao_conservador_so_na_groq(monkeypatch):
    assert L.teto_max_tokens('groq', 'qwen/qwen3.8-27b') == 1000
    assert L.teto_max_tokens('groq', 'openai/gpt-oss-120b') == 2048
    assert L.teto_max_tokens('groq', 'allam-2-7b') == 400
    # outros provedores: sem validacao local (producao usa 512 neles)
    for prov in ('nvidia', 'gemini', 'openrouter'):
        assert L.teto_max_tokens(prov, 'qualquer/modelo') is None
    # gpt-oss com raciocinio nao fica preso no 400
    assert L.teto_max_tokens('groq', 'openai/gpt-oss-20b') > 400
    posts = []
    _patch_httpx(monkeypatch, [], posts)
    with pytest.raises(L.MaxTokensAcimaOtpm) as ei:
        asyncio.run(_cliente(512).complete('s', 'u', 'allam-2-7b'))
    assert (ei.value.pedido, ei.value.limite) == (512, 400) and posts == []
    with pytest.raises(L.MaxTokensAcimaOtpm):
        asyncio.run(_cliente(2049).complete('s', 'u', 'openai/gpt-oss-120b'))
    assert posts == []


def test_producao_512_nos_modelos_groq_usados_e_nos_outros_provedores(monkeypatch):
    ok = {'choices': [{'message': {'content': 'x'}}]}
    posts = []
    _patch_httpx(monkeypatch, [_FakeResp(200, ok)] * 4, posts)
    for prov, mod in (('groq', 'openai/gpt-oss-120b'),
                      ('groq', 'openai/gpt-oss-20b'),
                      ('openrouter', 'google/gemma-4-31b-it:free'),
                      ('nvidia', 'nvidia/qualquer')):
        c = L.HttpLlmClient(provider=prov, api_key='k' * 10, max_tokens=512,
                            base_url='http://p.test/v1',
                            cache_enabled=False)
        assert asyncio.run(c.complete('s', 'u', mod)) == 'x'
    assert len(posts) == 4


def test_producao_manda_1024_nos_gpt_oss_da_groq_e_passa(monkeypatch):
    ok = {'choices': [{'message': {'content': 'x'}}]}
    posts = []
    _patch_httpx(monkeypatch, [_FakeResp(200, ok)] * 2, posts)
    for mod in ('openai/gpt-oss-120b', 'openai/gpt-oss-20b'):
        assert asyncio.run(_cliente(1024).complete('s', 'u', mod)) == 'x'
    assert [p['max_tokens'] for p in posts] == [1024, 1024]


def test_gpt_oss_aceitam_2048_do_multiround_e_1024_da_producao(monkeypatch):
    assert L.teto_max_tokens('groq', 'openai/gpt-oss-20b') == 2048
    assert L.teto_max_tokens('groq', 'openai/gpt-oss-120b') == 2048
    ok = {'choices': [{'message': {'content': 'x'}}]}
    posts = []
    _patch_httpx(monkeypatch, [_FakeResp(200, ok)] * 4, posts)
    for mt in (1024, 2048):
        for mod in ('openai/gpt-oss-20b', 'openai/gpt-oss-120b'):
            assert asyncio.run(_cliente(mt).complete('s', 'u', mod)) == 'x'
    assert [p['max_tokens'] for p in posts] == [1024, 1024, 2048, 2048]
