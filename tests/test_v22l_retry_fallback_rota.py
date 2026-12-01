# v22l (Driver 17:27, decisão registrada): BudgetedLlmClient encaminha
# complete_after_invalid com o MESMO teto por decisao (antes o runner
# real nunca alcancava o fallback de modelo do _FailoverLlmClient:
# getattr no budget devolvia None) e o relatorio do smoke exporta a
# rota REAL (modelo que respondeu), nao so a pedida. Testes NOVOS.
import pytest

from engine.agents.llm import BudgetedLlmClient, BudgetExceeded


class _InnerSemRota:
    async def complete(self, system, user, model):
        return '{"direction":"CALL","confidence":0.7,"rationale":"x"}'


class _InnerComRota:
    def __init__(self):
        self.fallback_calls = 0

    async def complete(self, system, user, model):
        return 'lixo-nao-json'

    async def complete_after_invalid(self, system, user, model):
        self.fallback_calls += 1
        return '{"direction":"PUT","confidence":0.6,"rationale":"rota2"}'


def test_budget_encaminha_fallback_com_mesmo_teto():
    import asyncio
    inner = _InnerComRota()
    b = BudgetedLlmClient(inner, 3)
    resp = asyncio.run(b.complete_after_invalid('s', 'u', 'm1'))
    assert inner.fallback_calls == 1
    assert 'PUT' in resp
    assert b.remaining == 2  # descontou do MESMO teto


def test_budget_fallback_sem_rota_cai_invalid_response():
    import asyncio
    b = BudgetedLlmClient(_InnerSemRota(), 3)
    with pytest.raises(ValueError):
        asyncio.run(b.complete_after_invalid('s', 'u', 'm1'))
    assert b.remaining == 3  # sem rota: nao desconta


def test_budget_fallback_respeita_teto():
    import asyncio
    b = BudgetedLlmClient(_InnerComRota(), 1)
    asyncio.run(b.complete('s', 'u', 'm1'))  # consome a unica chamada
    with pytest.raises(BudgetExceeded):
        asyncio.run(b.complete_after_invalid('s', 'u', 'm1'))


def test_runner_real_fallback_alcanca_failover():
    # Prova de ponta a ponta no caminho do runner: DirectionalAgent ->
    # BudgetedLlmClient -> _FailoverLlmClient. Resposta invalida, retry
    # invalido, fallback no MODELO seguinte valido.
    import asyncio

    import scripts.aceite_1_live_demo as runner
    from engine.agents.base import DirectionalAgent

    class _Ruim:
        async def complete(self, system, user, model):
            return 'nao-e-json'

    class _Bom:
        _last_response_model = 'modelo-b-real'

        async def complete(self, system, user, model):
            return ('{"direction":"CALL","confidence":0.8,'
                    '"rationale":"rota-b"}')

    failover = runner._FailoverLlmClient(
        [_Ruim(), _Bom()], ['modelo-a', 'modelo-b'], provider='teste',
        models_per_client=[['modelo-a'], ['modelo-b']])
    budgeted = BudgetedLlmClient(failover, 5)

    class _Inner:
        name = 'favor'

        async def analyze(self, candidate, context):
            return {}

    agente = DirectionalAgent(_Inner(), budgeted, 'modelo-a',
                              system_prompt='voce vota em JSON',
                              source_keys=('fechamentos',),
                              tolerant_parse=False,
                              retry_invalid_response=True)
    view = asyncio.run(agente.analyze_direction(
        None, dict(fechamentos={'eligible': ['x']})))
    assert view['status'] == 'available'
    assert view['direction'] == 'CALL'
    # a rota REAL ficou registrada no failover (modelo pedido + real)
    assert (1, 'modelo-b', 'modelo-b-real') in failover.route_models


def test_smoke_report_exporta_rota_real_quando_ha():
    import scripts.aceite_1_live_demo as runner

    class _E:
        id = 'favor'
        status = 'available'
        action = 'CALL'
        confidence = 0.8
        reason_code = 'call'

    view = dict(records={}, envelope=type('Env', (), {'agents': [_E()]}))
    rep = runner._smoke_vote_report(view, [], 'teste', route_models=[
        (1, 'modelo-b', 'modelo-b-real')])
    assert rep['route_models'] == [[1, 'modelo-b', 'modelo-b-real']]
    # sem route_models: relatorio identico ao legado (sem a chave)
    rep2 = runner._smoke_vote_report(view, [], 'teste')
    assert 'route_models' not in rep2


def test_export_votes_jsonl_le_action_e_rationales(tmp_path):
    # Driver 17:31 (smoke e1496b6 NAO PASS): o export saia
    # direction=null/rationale=null porque lia chaves que o record
    # normalizado nao guarda ('direction'/'rationale'); a fonte real
    # e action + o dict 'rationales' do collected.
    import json

    import scripts.aceite_1_live_demo as runner

    collected = dict(
        records={
            'favor': dict(status='available', action='CALL',
                          confidence=0.51, reason_code='call'),
            'synthesis': dict(status='unavailable', action=None,
                              confidence=None,
                              reason_code='model_unavailable'),
        },
        rationales={'favor': 'fluxo comprador no fechamento'},
    )
    runner._export_votes_jsonl(tmp_path, 'ciclo-1', collected,
                               utc=lambda: 1763840000.0)
    arquivos = list(tmp_path.glob('votes-*.jsonl'))
    assert len(arquivos) == 1
    linha = json.loads(arquivos[0].read_text(encoding='utf-8'))
    assert linha['cycle_id'] == 'ciclo-1'
    assert linha['votes']['favor']['direction'] == 'CALL'
    assert linha['votes']['favor']['confidence'] == 0.51
    assert linha['votes']['favor']['rationale'] == \
        'fluxo comprador no fechamento'
    assert linha['votes']['synthesis']['direction'] is None
    assert linha['votes']['synthesis']['rationale'] is None
    assert linha['votes']['synthesis']['reason_code'] == \
        'model_unavailable'


def test_export_votes_jsonl_sem_rationales_sai_null(tmp_path):
    # collected sem o dict 'rationales' (ex.: caminho legado):
    # rationale=null documentado, direction ainda correto.
    import json

    import scripts.aceite_1_live_demo as runner

    collected = dict(records={
        'favor': dict(status='available', action='PUT',
                      confidence=0.42, reason_code='put')})
    runner._export_votes_jsonl(tmp_path, 'ciclo-2', collected,
                               utc=lambda: 1763840000.0)
    linha = json.loads(
        next(tmp_path.glob('votes-*.jsonl')).read_text(
            encoding='utf-8'))
    assert linha['votes']['favor']['direction'] == 'PUT'
    assert linha['votes']['favor']['rationale'] is None


class _InnerComRotulo:
    def __init__(self):
        self.rotulos = []

    async def complete(self, system, user, model, *, agent=None):
        self.rotulos.append(('complete', agent))
        return 'lixo'

    async def complete_after_invalid(self, system, user, model,
                                     *, agent=None):
        self.rotulos.append(('fallback', agent))
        return '{"direction":"CALL","confidence":0.7,"rationale":"r"}'


def test_budget_fallback_propaga_rotulo_do_agente():
    # v22x36zd (decisão registrada): complete_after_invalid ganhou o
    # parametro agent (faltava; com interno que aceita agent= dava
    # NameError, que o base.py NAO captura - voto invalido 2x nao pode
    # derrubar o ciclo).
    import asyncio
    inner = _InnerComRotulo()
    b = BudgetedLlmClient(inner, 3)
    resp = asyncio.run(b.complete_after_invalid('s', 'u', 'm1', agent='favor'))
    assert 'CALL' in resp
    assert inner.rotulos == [('fallback', 'favor')]
    assert b.remaining == 2


def test_agente_invalido_2x_cai_no_fallback_sem_excecao():
    # v22x36zd: prova no nivel do agente - resposta invalida, retry
    # invalido, fallback de modelo valido: voto sai, sem excecao.
    import asyncio

    from engine.agents.base import DirectionalAgent
    inner = _InnerComRotulo()
    budgeted = BudgetedLlmClient(inner, 5)

    class _Inner:
        name = 'favor'

        async def analyze(self, candidate, context):
            return {}

    agente = DirectionalAgent(_Inner(), budgeted, 'modelo-a',
                              system_prompt='voce vota em JSON',
                              source_keys=('fechamentos',),
                              tolerant_parse=False,
                              retry_invalid_response=True)
    view = asyncio.run(agente.analyze_direction(
        None, dict(fechamentos={'eligible': ['x']})))
    assert view['status'] == 'available' and view['direction'] == 'CALL'
    assert ('fallback', 'favor') in inner.rotulos


def test_agente_invalido_2x_fallback_invalido_vira_invalid_response():
    # v22x36zd: fallback TAMBEM invalido = abstencao invalid_response
    # registrada, NUNCA excecao escapando do agente.
    import asyncio

    from engine.agents.base import DirectionalAgent

    class _TudoRuim:
        async def complete(self, system, user, model, *, agent=None):
            return 'lixo'

        async def complete_after_invalid(self, system, user, model,
                                         *, agent=None):
            return 'lixo-tambem'

    budgeted = BudgetedLlmClient(_TudoRuim(), 5)

    class _Inner:
        name = 'contra'

        async def analyze(self, candidate, context):
            return {}

    agente = DirectionalAgent(_Inner(), budgeted, 'modelo-a',
                              system_prompt='voce vota em JSON',
                              source_keys=('fechamentos',),
                              tolerant_parse=False,
                              retry_invalid_response=True)
    view = asyncio.run(agente.analyze_direction(
        None, dict(fechamentos={'eligible': ['x']})))
    assert view['status'] != 'available'
    assert view['reason_code'] == 'invalid_response'
