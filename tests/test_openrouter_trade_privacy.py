"""Only synthetic fixtures. Every HTTP request is intercepted locally."""
import json
from datetime import datetime, timezone

import httpx
import pytest

from engine.agents.llm import (
    HttpLlmClient, OPENROUTER_TRADE_CONTEXT, OpenRouterContextUnavailable,
)
from engine.agents.model_adapter import ModelUnavailable
from scripts.aceite_1_live_demo import _FailoverLlmClient

FREE = 'nvidia/nemotron-3.5-lightning:free'
BLOCKED = {
    'token': 'canary-token-exemplo', 'api_key': 'canary-chave-exemplo',
    'secret': 'canary-secret-exemplo', 'account': 'canary-conta-exemplo',
    'loginid': 'canary-login-exemplo', 'contract_id': 'canary-contrato-exemplo',
    'balance': 'canary-saldo-exemplo', 'email': 'canary@example.invalid',
    'hostname': 'canary.invalid', 'nome': 'canary-nome-exemplo',
    'path': 'C:/canary/caminho',
}
SAFE_USER = {'par': 'EURUSD', 'hora': 1797000000123, 'direcao': 'ESPERAR',
             'resultado': None, 'votos': [{'agente': 'analyst_technical',
                                           'direcao': 'CALL'},
                                          {'agente': 'risk_debate',
                                           'direcao': None}]}


def _raw():
    return dict(papel='synthesis', par='frxEURUSD', hora=1797000000123,
                direcao=BLOCKED['email'], resultado=BLOCKED['balance'],
                votos=[dict(agent='analyst_technical', status='available',
                            action='CALL', rationale=BLOCKED['path'], **BLOCKED),
                       dict(agent='risk_debate', status='unavailable',
                            action=BLOCKED['contract_id']),
                       dict(agent=BLOCKED['nome'], status='available', action='PUT')],
                **BLOCKED)


def _client():
    return HttpLlmClient(provider='openrouter', api_key='fixture-http-only',
                         openrouter_trade_fallback=True, cache_enabled=False,
                         max_tokens=512)



def _runner_client(monkeypatch, mode):
    from types import SimpleNamespace
    from keyring.backends import Windows
    from scripts.aceite_1_live_demo import _real_llm_factory

    monkeypatch.setattr(Windows, 'WinVaultKeyring', lambda: SimpleNamespace(
        get_password=lambda *_: 'fixture-http-only'))
    monkeypatch.setenv('AI_PROVIDERS_CHAIN', 'openrouter')
    monkeypatch.setenv('AI_LLM_USERNAMES_OPENROUTER', 'fixture-id')
    monkeypatch.setenv('AI_MODELS_OPENROUTER', FREE)
    monkeypatch.delenv('AI_PROVIDERS_EXCLUDE', raising=False)
    return _real_llm_factory(SimpleNamespace(expected_env=mode,
                                             llm_service='fixture-service',
                                             llm_model=FREE))


def _intercept(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: client(
        transport=httpx.MockTransport(handler), **kw))


def _accepted():
    return httpx.Response(200, json={
        'choices': [{'message': {'content': '{"direction":"CALL","confidence":0.5,"rationale":"votos"}'}}],
    })


def _assert_exact(request, *, zdr):
    assert str(request.url) == 'https://openrouter.ai/api/v1/chat/completions'
    assert request.headers['Authorization'] == 'Bearer fixture-http-only'
    body = json.loads(request.content)
    assert set(body) == {'model', 'messages', 'max_tokens', 'provider'}
    assert body['model'] == FREE
    assert body['max_tokens'] == 512
    assert body['provider'] == dict({'max_price': {'prompt': 0, 'completion': 0,
                                                   'request': 0}}, **({'zdr': True} if zdr else {}))
    sys, user = body['messages']
    assert sys == {'role': 'system', 'content': (
        'Sintetize apenas os votos direcionais disponíveis; não presuma dados '
        'de mercado nem invente fontes. Sem evidência suficiente ou em empate, '
        'use direction null. Retorne apenas JSON com direction CALL, PUT ou null, '
        'confidence numérica de 0 a 1 e rationale curta e não vazia.')}
    assert set(user) == {'role', 'content'} and user['role'] == 'user'
    assert json.loads(user['content']) == SAFE_USER  # exactly five keys, including nesting
    for prohibited in (*BLOCKED.values(), 'fixture-http-only'):
        assert prohibited not in request.content.decode()


@pytest.mark.asyncio
async def test_fallback_trade_payload_exact_with_zdr_retry(monkeypatch, caplog):
    requested = []

    def handle(req):
        requested.append(req)
        if len(requested) == 1:
            return httpx.Response(404, json={'error': {
                'message': 'No endpoints found matching your data policy. ' + BLOCKED['token']}})
        return _accepted()

    _intercept(monkeypatch, handle)
    caplog.set_level('INFO', logger='engine.agents.llm')
    # First route fails, then the real engine failover calls the HTTP client.
    class Unavailable:
        async def complete(self, *_):
            raise TimeoutError

    fc = _FailoverLlmClient([Unavailable(), _client()], ['mock', FREE],
                            provider='groq+openrouter',
                            models_per_client=[['mock'], [FREE]])
    fc.route_providers = ['groq', 'openrouter']
    reset = OPENROUTER_TRADE_CONTEXT.set(_raw())
    try:
        assert json.loads(await fc.complete(str(BLOCKED), str(BLOCKED),
                                            'mock', agent='synthesis'))['direction'] == 'CALL'
    finally:
        OPENROUTER_TRADE_CONTEXT.reset(reset)
    assert len(requested) == 2
    _assert_exact(requested[0], zdr=True)
    _assert_exact(requested[1], zdr=False)
    assert 'openrouter_contexto_redigido' in caplog.text
    assert 'openrouter_zdr_incompativel' in caplog.text
    assert all(v not in caplog.text for v in BLOCKED.values())


@pytest.mark.asyncio
async def test_fallback_skips_unavailable_role_and_keeps_other_route(monkeypatch):
    _intercept(monkeypatch, lambda _: pytest.fail('OpenRouter HTTP not permitted'))
    class Available:
        async def complete(self, *_):
            return 'local fixture response'
    client = _client()
    fc = _FailoverLlmClient([client, Available()], ['mock', FREE],
                            provider='openrouter+groq',
                            models_per_client=[[FREE], ['mock']])
    fc.route_providers = ['openrouter', 'groq']
    assert await fc.complete('s', 'u', 'mock', agent='analyst_news') == 'local fixture response'
    assert fc.calls_log[0][3:5] == ('skip', 'OpenRouterContextUnavailable')
    only = _FailoverLlmClient([client], [FREE], provider='openrouter')
    with pytest.raises(ModelUnavailable):
        await only.complete('s', 'u', FREE, agent='analyst_news')


@pytest.mark.asyncio
async def test_fallback_requires_trade_scope_free_model_and_valid_market_data(monkeypatch):
    _intercept(monkeypatch, lambda _: pytest.fail('OpenRouter HTTP not permitted'))
    client = _client()
    for context, model in ((None, FREE), (_raw(), FREE.removesuffix(':free')),
                           (dict(_raw(), par=BLOCKED['hostname']), FREE),
                           (dict(_raw(), hora=BLOCKED['loginid']), FREE),
                           (dict(_raw(), votos=[]), FREE)):
        reset = OPENROUTER_TRADE_CONTEXT.set(context)
        try:
            with pytest.raises(OpenRouterContextUnavailable):
                await client.complete('s', 'u', model)
        finally:
            OPENROUTER_TRADE_CONTEXT.reset(reset)


@pytest.mark.asyncio
async def test_collection_has_identical_redaction_in_demo_and_real(monkeypatch):
    from engine.agents.team import build_team
    from engine.orchestrator import Orchestrator
    from test_directional_selection import S

    requests = []

    def handle(req):
        requests.append(req)
        return _accepted()

    _intercept(monkeypatch, handle)
    by_mode = {}
    for mode in ('demo', 'real'):
        requests.clear()
        fc = _runner_client(monkeypatch, mode)
        team = build_team(fc, FREE, profile='forex_v1', directional_enabled=True,
                          numeric_directional_enabled=True, memory_enabled=False)
        orch = Orchestrator(
            conn=None, agents=team, clock=lambda: datetime.fromtimestamp(
                SAFE_USER['hora'] / 1000, tz=timezone.utc),
        )
        # A synthetic local technical result, not an inference call or a trade.
        technical = next(a for a in team if a.name == 'analyst_technical')

        async def technical_vote(*_):
            return dict(status='available', direction='CALL', confidence=0.8,
                        rationale=BLOCKED['email'], reason_code='call')

        monkeypatch.setattr(technical, 'analyze_direction', technical_vote)
        result = await orch.collect_forex_votes(
            None, trusted_scope=dict(S),
            eligible_symbols=frozenset({'frxEURUSD'}),
            contexts={'analyst_news': {'forex_news_packet': [BLOCKED]},
                      **{role: {'indicators': {'rsi': 50}}
                         for role in ('favor', 'contra', 'risk_debate', 'multiround_debate')}},
        )
        rec = result['records']
        assert rec['analyst_technical']['status'] == 'available'
        for role in ('analyst_news', 'risk_debate', 'multiround_debate', 'favor', 'contra'):
            assert rec[role]['status'] == 'unavailable'
            assert rec[role]['reason_code'] in ('model_unavailable', 'missing')
        assert len(requests) == 1 and rec['synthesis']['status'] == 'available'
        by_mode[mode] = requests[0].content
        body = json.loads(requests[0].content)
        trade = json.loads(body['messages'][1]['content'])
        assert set(trade) == set(SAFE_USER)
        assert trade['hora'] == SAFE_USER['hora']  # clock of the decision, not scope cutoff
        assert [v for v in trade['votos'] if v['direcao']] == [
            {'agente': 'analyst_technical', 'direcao': 'CALL'}]
        assert all(set(v) == {'agente', 'direcao'} for v in trade['votos'])
        assert all(v not in requests[0].content.decode() for v in BLOCKED.values())
        assert OPENROUTER_TRADE_CONTEXT.get() is None
    assert by_mode['demo'] == by_mode['real']


@pytest.mark.asyncio
async def test_generic_http_error_does_not_disable_zdr(monkeypatch):
    requests = []

    def handler(req):
        requests.append(req)
        return httpx.Response(400, json={'error': {'message': 'unrelated error'}})

    _intercept(monkeypatch, handler)
    reset = OPENROUTER_TRADE_CONTEXT.set(_raw())
    try:
        with pytest.raises(httpx.HTTPStatusError):
            await _client().complete('s', 'u', FREE)
    finally:
        OPENROUTER_TRADE_CONTEXT.reset(reset)
    assert len(requests) == 1
    _assert_exact(requests[0], zdr=True)
