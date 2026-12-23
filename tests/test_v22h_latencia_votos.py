# v22h (decisão registrada, verificado via relay do parent):
# (1) HttpLlmClient ganha max_tokens/reasoning_effort ADITIVOS (voto e
# JSON curto; default do provedor NIM — max_tokens 16384 + reasoning
# high — custava 10-13s por chamada e estourou o teto de 12s no
# risk/favor/contra do smoke v22g 11:59); (2) favor+contra em PARALELO
# apos a sintese (dependem so dela; no smoke custaram 12,3s cada em
# sequencia). Sem mexer em quorum/limiar/ordem; defaults legado
# byte-identicos. Testes NOVOS; nenhum teste antigo alterado.
import asyncio
import json
import time

import pytest

import scripts.aceite_1_live_demo as runner
import test_aceite1_fixes_driver as fixes


def test_payload_legado_nao_leva_max_tokens_nem_reasoning():
    """Default ADITIVO: sem os kwargs o payload e identico ao legado
    (NUNCA incluir os campos por conta propria muda o comportamento
    do provedor)."""
    from engine.agents.llm import HttpLlmClient
    c = HttpLlmClient(provider='nvidia', api_key='sk-teste-v22h',
                      base_url='https://example.invalid/chat')
    body = c._payload('modelo-x', 'sys', 'user')
    assert body == {'model': 'modelo-x',
                    'messages': [{'role': 'system', 'content': 'sys'},
                                 {'role': 'user', 'content': 'user'}]}, body


def test_payload_com_cap_e_thinking_off_e_validacao():
    from engine.agents.llm import HttpLlmClient
    c = HttpLlmClient(provider='nvidia', api_key='sk-teste-v22h',
                      base_url='https://example.invalid/chat',
                      max_tokens=512, reasoning_effort='none')
    body = c._payload('modelo-x', 'sys', 'user')
    assert body['max_tokens'] == 512
    assert body['reasoning_effort'] == 'none'
    for ruim in (0, -1, 32769, 1.5, '512'):
        with pytest.raises(ValueError):
            HttpLlmClient(provider='nvidia', api_key='sk-teste-v22h',
                          base_url='https://example.invalid/chat',
                          max_tokens=ruim)
    with pytest.raises(ValueError):
        HttpLlmClient(provider='nvidia', api_key='sk-teste-v22h',
                      base_url='https://example.invalid/chat',
                      reasoning_effort='turbo')


def test_factory_do_runner_opta_cap_thinking_off_e_cache_off():
    """Mesmo cuidado do 5s/concorrencia 6 (decisão registrada): prova pelo
    caminho REAL — o _real_llm_factory monta os clientes do failover
    com cache OFF + max_tokens 512 + reasoning OFF."""
    import argparse
    import sys
    import types
    mod_win = types.ModuleType('keyring.backends.Windows')

    class _KrFake:
        def get_password(self, service, username):
            return 'sk-teste-v22h'

    mod_win.WinVaultKeyring = _KrFake
    monkeymods = {'keyring': types.ModuleType('keyring'),
                  'keyring.backends': types.ModuleType('keyring.backends'),
                  'keyring.backends.Windows': mod_win}
    import unittest.mock as mock
    with mock.patch.dict(sys.modules, monkeymods), \
         mock.patch.dict('os.environ', {}, clear=False):
        import os
        os.environ.pop('AI_LLM_USERNAMES', None)
        os.environ.pop('AI_MODELS', None)
        args = argparse.Namespace(llm_service='lsvc', llm_username='u0',
                                  llm_model='modelo-x')
        cliente = runner._real_llm_factory(args)
    assert cliente._clients
    for c in cliente._clients:
        assert c._cache_enabled is False
        assert c._max_tokens == 512
        assert c._reasoning_effort == 'none'


def _coleta_com_intervalos(parallel_favor_contra):
    """Roda a coleta com LLM lento (0,3s/chamada) e devolve os
    intervalos (inicio, fim) de analyze_direction por agente."""
    from engine.agents.team import build_team
    from engine.orchestrator import Orchestrator
    from test_v21_ciclo import _contexts, _scope_for
    from test_v22f_coleta_ancorada import _ClienteLento
    client = _ClienteLento()
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True,
                      numeric_directional_enabled=True,
                      azathoth_directional_enabled=True,
                      memory_enabled=False)
    runner._wrap_agent_analyze(team)
    intervalos = {}

    def _envolve(agente):
        original = agente.analyze_direction

        async def marcado(*a, **kw):
            ini = time.monotonic()
            try:
                return await original(*a, **kw)
            finally:
                intervalos[agente.name] = (ini, time.monotonic())

        return marcado

    for agente in team:
        if hasattr(agente, 'analyze_direction'):
            agente.analyze_direction = _envolve(agente)
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    orch = Orchestrator(conn=None, agents=team)
    kw = dict(monotonic=lambda: 100.0, parallel_specialists=True,
              cycle_anchor_mono=100.0, parallel_concurrency=6)
    if parallel_favor_contra is not None:
        kw['parallel_favor_contra'] = parallel_favor_contra
    asyncio.run(orch.collect_forex_votes(
        None, trusted_scope=_scope_for('frxEURUSD'),
        eligible_symbols=frozenset(['frxEURUSD']), contexts=ctx, **kw))
    return intervalos


def test_favor_contra_em_paralelo_com_optin():
    """decisão registrada: favor e contra dependem SO da sintese — com o
    opt-in rodam JUNTOS (intervalos se sobrepoem), sem somar 12,3s +
    12,3s como no smoke v22g 11:59."""
    intervalos = _coleta_com_intervalos(True)
    assert 'favor' in intervalos and 'contra' in intervalos, intervalos
    fi, ff = intervalos['favor']
    ci, cf = intervalos['contra']
    assert max(fi, ci) < min(ff, cf), intervalos  # sobreposicao real
    # E DEPOIS da sintese (fase anterior intacta).
    assert 'synthesis' in intervalos
    assert min(fi, ci) >= intervalos['synthesis'][1] - 0.05, intervalos


def test_favor_contra_sequencial_sem_optin_legado_intacto():
    """Default legado (sem o kwarg): favor termina ANTES de contra
    comecar — caminho byte-a-byte preservado."""
    intervalos = _coleta_com_intervalos(None)
    assert 'favor' in intervalos and 'contra' in intervalos, intervalos
    assert intervalos['favor'][1] <= intervalos['contra'][0] + 0.02, \
        intervalos


@pytest.mark.asyncio
async def test_runner_real_passa_parallel_favor_contra(
        tmp_path, monkeypatch, capsys):
    """Mesmo cuidado do 5s: o runner REAL passa parallel_favor_contra=
    True na coleta — sem isso a v22h ficaria inerte no default
    sequencial do engine. Caminho de integracao completo (harness)."""
    ws_holder = {}
    clock = {'t': 1000738.5}
    stop_flag = {'stop': False}
    kwargs = fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                       clock, False)
    from test_v22f_coleta_ancorada import _FeedComLag
    kwargs['feeds_factory'] = lambda: {s: _FeedComLag(s, 2)
                                       for s in runner.PAIRS}
    vistos = []
    coleta_real = runner.Orchestrator.collect_forex_votes

    async def espiada(self, *a, **kw):
        vistos.append(kw.get('parallel_favor_contra'))
        return await coleta_real(self, *a, **kw)

    monkeypatch.setattr(runner.Orchestrator, 'collect_forex_votes', espiada)
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = json.loads(capsys.readouterr().out)
    assert code == 0, out
    assert vistos and all(v is True for v in vistos), vistos


class _ClienteRoteado:
    """Cliente fake que registra as chamadas; pode falhar sempre."""

    def __init__(self, nome, erro=None):
        self.nome = nome
        self.erro = erro
        self.chamadas = []

    async def complete(self, system, user, model):
        self.chamadas.append(model)
        if self.erro is not None:
            raise self.erro
        return '{"direction":"CALL","confidence":0.7,"rationale":"ok"}'


@pytest.mark.asyncio
async def test_failover_modelos_por_cliente_nunca_cruza_provedor():
    """decisão registrada: cadeia Ultra -> Gemini — timeout no 1o cliente
    cai no 2o com o MODELO DO 2o (nunca tenta o modelo do Ultra na
    Gemini nem vice-versa)."""
    a = _ClienteRoteado('nvidia', erro=TimeoutError('simulado'))
    b = _ClienteRoteado('gemini')
    fo = runner._FailoverLlmClient(
        [a, b], ['nvidia/ultra-x'], provider='nvidia+gemini',
        models_per_client=[['nvidia/ultra-x'], ['gemini-flash-x']])
    out = await fo.complete('sys', 'user', 'qualquer')
    assert out.startswith('{')
    assert a.chamadas == ['nvidia/ultra-x'], a.chamadas
    assert b.chamadas == ['gemini-flash-x'], b.chamadas


@pytest.mark.asyncio
async def test_failover_sem_kwarg_mantem_mesma_lista_legado():
    """Default (sem models_per_client): TODOS os clientes tentam a
    MESMA lista de modelos — comportamento v20 byte-identico."""
    a = _ClienteRoteado('k0', erro=TimeoutError('simulado'))
    b = _ClienteRoteado('k1')
    fo = runner._FailoverLlmClient([a, b], ['m1', 'm2'], provider='nvidia')
    await fo.complete('sys', 'user', 'x')
    # Enumeracao legado (clientes x modelos): timeout em (a,m1) cai em
    # (a,m2); novo timeout cai na proxima CHAVE (b,m1).
    assert a.chamadas == ['m1', 'm2'], a.chamadas
    assert b.chamadas == ['m1'], b.chamadas


def _stub_keyring(monkeypatch):
    import sys
    import types
    mod_win = types.ModuleType('keyring.backends.Windows')

    class _KrFake:
        def get_password(self, service, username):
            return 'sk-teste-v22h-' + str(username)

    mod_win.WinVaultKeyring = _KrFake
    monkeypatch.setitem(sys.modules, 'keyring', types.ModuleType('keyring'))
    monkeypatch.setitem(sys.modules, 'keyring.backends',
                        types.ModuleType('keyring.backends'))
    monkeypatch.setitem(sys.modules, 'keyring.backends.Windows', mod_win)


def _args_factory():
    import argparse
    return argparse.Namespace(llm_service='lsvc', llm_username='u0',
                              llm_model='nvidia/ultra-x')


def test_factory_cadeia_multi_provedor(monkeypatch):
    """decisão registrada: AI_PROVIDERS_CHAIN monta Ultra -> Gemini ->
    OpenRouter, cada um com SEUS modelos/envs, chaves do Vault por
    username, reasoning so na NVIDIA, cache OFF e max_tokens em todas.
    Provedor sem configuracao e pulado; Groq so entra configurado."""
    _stub_keyring(monkeypatch)
    monkeypatch.setenv('AI_PROVIDERS_CHAIN', 'nvidia,gemini,openrouter')
    monkeypatch.setenv('AI_LLM_USERNAMES_GEMINI', 'g0')
    monkeypatch.setenv('AI_MODELS_GEMINI', 'gemini-flash-x')
    monkeypatch.setenv('AI_LLM_USERNAMES_OPENROUTER', 'o0')
    monkeypatch.setenv('AI_MODELS_OPENROUTER', 'or-x')
    monkeypatch.delenv('AI_LLM_USERNAMES', raising=False)
    monkeypatch.delenv('AI_MODELS', raising=False)
    monkeypatch.delenv('AI_API_BASE_URL', raising=False)
    fo = runner._real_llm_factory(_args_factory())
    assert len(fo._clients) == 3
    assert fo._models_per_client == [['nvidia/ultra-x'],
                                     ['gemini-flash-x'], ['or-x']]
    assert fo.provider == 'nvidia+gemini+openrouter'
    urls = [c.base_url for c in fo._clients]
    assert urls[0] == runner._PROVIDER_URLS_RUNNER['nvidia']
    assert urls[1] == runner._PROVIDER_URLS_RUNNER['gemini']
    assert urls[2] == runner._PROVIDER_URLS_RUNNER['openrouter']
    assert fo._clients[0]._reasoning_effort == 'none'  # so nvidia
    assert fo._clients[1]._reasoning_effort is None
    assert fo._clients[2]._reasoning_effort is None
    for c in fo._clients:
        assert c._cache_enabled is False
        assert c._max_tokens == 512
        assert c._request_timeout_s == 8.0  # ciclo 40s


def test_factory_sem_chain_mantem_legado_nvidia(monkeypatch):
    """Sem AI_PROVIDERS_CHAIN: 1 chave + 1 modelo nvidia (legado), e a
    base_url respeita AI_API_BASE_URL (o smoke no Windows usa a env)."""
    _stub_keyring(monkeypatch)
    for v in ('AI_PROVIDERS_CHAIN', 'AI_LLM_USERNAMES', 'AI_MODELS'):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv('AI_API_BASE_URL', 'https://example.invalid/nim')
    fo = runner._real_llm_factory(_args_factory())
    assert len(fo._clients) == 1
    assert fo._models_per_client == [['nvidia/ultra-x']]
    assert fo._clients[0].base_url == 'https://example.invalid/nim'
    assert fo._clients[0].provider == 'nvidia'


def test_factory_pula_provedor_sem_config(monkeypatch):
    """Provedor na cadeia SEM usuarios ou SEM modelos configurados e
    pulado (nunca inventa ID de modelo nem URL)."""
    _stub_keyring(monkeypatch)
    monkeypatch.setenv('AI_PROVIDERS_CHAIN', 'nvidia,gemini')
    monkeypatch.delenv('AI_LLM_USERNAMES', raising=False)
    monkeypatch.delenv('AI_MODELS', raising=False)
    monkeypatch.delenv('AI_API_BASE_URL', raising=False)
    monkeypatch.delenv('AI_LLM_USERNAMES_GEMINI', raising=False)
    monkeypatch.delenv('AI_MODELS_GEMINI', raising=False)
    fo = runner._real_llm_factory(_args_factory())
    assert len(fo._clients) == 1
    assert fo._clients[0].provider == 'nvidia'


@pytest.mark.asyncio
async def test_route_models_registra_modelo_real_devolvido():
    """registro: OpenRouter 'openrouter/free' e roteador — o
    failover registra (key_idx, modelo_pedido, modelo_real) por
    sucesso, senao o p50/p95 mistura modelos."""
    a = _ClienteRoteado('nvidia', erro=TimeoutError('simulado'))
    b = _ClienteRoteado('openrouter')
    b._last_response_model = 'qwen/qwen3.8-27b'  # roteador escolheu
    fo = runner._FailoverLlmClient(
        [a, b], ['nvidia/ultra-x'], provider='nvidia+openrouter',
        models_per_client=[['nvidia/ultra-x'], ['openrouter/free']])
    await fo.complete('sys', 'user', 'x')
    assert fo.route_models == [(1, 'openrouter/free',
                                'qwen/qwen3.8-27b')], fo.route_models


def test_factory_openrouter_limita_a_20_rpm(monkeypatch):
    """registro: OpenRouter free = 20 RPM compartilhados — o
    cliente sai com rpm_limit 20 (default do engine e 40)."""
    _stub_keyring(monkeypatch)
    monkeypatch.setenv('AI_PROVIDERS_CHAIN', 'openrouter')
    monkeypatch.setenv('AI_LLM_USERNAMES_OPENROUTER', 'o0')
    monkeypatch.setenv('AI_MODELS_OPENROUTER', 'openrouter/free')
    fo = runner._real_llm_factory(_args_factory())
    assert len(fo._clients) == 1
    assert fo._clients[0]._rpm_limit == 20
