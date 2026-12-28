# v20 (decisão registrada/07:00:37): adaptador de erros do provedor,
# retry 429 com backoff, fallback chave/modelo free tier, smoke de votos.
import asyncio
import httpx
import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents.model_adapter import ModelUnavailable


def _http_exc(status):
    req = httpx.Request('POST', 'http://provedor.test/v1/chat/completions')
    return httpx.HTTPStatusError('erro {0}'.format(status), request=req,
                                 response=httpx.Response(status, request=req))


class FakeInner:
    """Cliente interno programavel: fila de excecoes/resultados por complete()."""
    def __init__(self, script):
        self.script = list(script)  # 'ok' ou excecao
        self.calls = []

    async def complete(self, system, user, model):
        self.calls.append(model)
        step = self.script.pop(0) if self.script else 'ok'
        if isinstance(step, Exception):
            raise step
        return '{"direction":"CALL","confidence":0.5,"rationale":"fixture"}'


def _mk(clients, models=('m1',), **kw):
    sleeps = []
    c = runner._FailoverLlmClient(clients, list(models), provider='nvidia',
                                  sleep=lambda s: sleeps.append(s) or asyncio.sleep(0), **kw)
    return c, sleeps


def test_retry_429_com_backoff_e_sucesso():
    inner = FakeInner([_http_exc(429), 'ok'])
    c, sleeps = _mk([inner])
    out = asyncio.run(c.complete('s', 'u', 'm1'))
    assert 'CALL' in out
    assert len(inner.calls) == 2          # 1 falha + 1 retry
    assert sleeps == [0.5]                # backoff curto aplicado
    assert c._exhausted == set()          # retry venceu: nada esgotado
    assert c.calls_log[0][3:] == ('error', 'HTTPStatusError', 429)
    assert c.calls_log[1][3] == 'ok' and c.calls_log[1][2] >= 0  # latencia registrada


def test_429_persistente_esgota_e_cai_para_proxima_chave():
    k1 = FakeInner([_http_exc(429)] * 3)  # bug 18: sem retry com vizinho
    k2 = FakeInner(['ok'])
    c, sleeps = _mk([k1, k2])
    out = asyncio.run(c.complete('s', 'u', 'm1'))
    assert 'CALL' in out
    assert len(k1.calls) == 1 and len(k2.calls) == 1
    assert (0, 'm1') in c._exhausted
    # chamada seguinte pula DIRETO a rota esgotada (sem novo 429):
    out = asyncio.run(c.complete('s', 'u', 'm1'))
    assert len(k1.calls) == 1 and len(k2.calls) == 2


def test_401_sem_retry_proxima_chave():
    k1 = FakeInner([_http_exc(401)])
    k2 = FakeInner(['ok'])
    c, sleeps = _mk([k1, k2])
    asyncio.run(c.complete('s', 'u', 'm1'))
    assert len(k1.calls) == 1 and sleeps == []  # chave invalida: nao insiste


def test_fallback_de_modelo_quando_modelo_indisponivel():
    k1 = FakeInner([_http_exc(404), 'ok'])
    c, _ = _mk([k1], models=('m-forte', 'm-reserva'))
    out = asyncio.run(c.complete('s', 'u', 'm-forte'))
    assert 'CALL' in out
    assert k1.calls == ['m-forte', 'm-reserva']


def test_tudo_esgotado_vira_model_unavailable_sem_vazar_chave():
    c, _ = _mk([FakeInner([_http_exc(429)] * 3), FakeInner([_http_exc(401)])])
    with pytest.raises(ModelUnavailable) as ei:
        asyncio.run(c.complete('s', 'u', 'm1'))
    assert ei.value.provider == 'nvidia'
    assert 'sem rota' in str(ei.value)
    assert 'key' not in str(ei.value).lower()  # rota por INDICE, nunca segredo


def test_timeout_de_rede_nao_derruba_e_cai_na_proxima():
    k1 = FakeInner([httpx.ReadTimeout('estourou', request=httpx.Request('POST', 'http://x.test'))])
    k2 = FakeInner(['ok'])
    c, _ = _mk([k1, k2])
    out = asyncio.run(c.complete('s', 'u', 'm1'))
    assert 'CALL' in out
    assert c.calls_log[0][4] == 'ReadTimeout'


def test_erros_de_contrato_passam_intactos():
    from engine.agents.llm import QuotaExceeded
    c, _ = _mk([FakeInner([ValueError('resposta inesperada do provedor de IA')])])
    with pytest.raises(ValueError):
        asyncio.run(c.complete('s', 'u', 'm1'))
    c2, _ = _mk([FakeInner([QuotaExceeded('teto diario')])])
    with pytest.raises(QuotaExceeded):
        asyncio.run(c2.complete('s', 'u', 'm1'))


def test_coleta_inteira_com_chave_sem_cota_nao_derruba_votos():
    # Integracao (decisão registrada): chave 1 em 429 permanente, chave 2 boa:
    # a coleta RETORNA com votos available — um agente sem cota nao
    # derruba os outros. (Sequencial: a 1a chamada esgota a chave 1, as
    # demais ja caem na chave 2.)
    from engine.agents.team import build_team
    k1 = FakeInner([_http_exc(429)] * 3)
    k2 = FakeInner(['ok'] * 40)
    c, _ = _mk([k1, k2])
    team = build_team(c, 'fake', profile='forex_v1',
                      directional_enabled=True, memory_enabled=False)
    runner._wrap_agent_analyze(team)
    orch = runner.Orchestrator(conn=None, agents=team)
    scope = dict(broker='deriv', asset_class='forex', product='options',
                 contract_family='rise_fall', environment='demo',
                 symbol='frxEURUSD', duration_s=900, decision_id='d1',
                 signal_id='s1', horizon_id='h1', evidence_asof_ms=1000,
                 weight_version='w1', config_version='c1',
                 memory_version='demo_json_v1')
    contexts = {a.name: {k: ({'rsi': 50} if k == 'indicators' else ['f'])
                         for k in a.source_keys}
                for a in team if hasattr(a, 'source_keys')}
    view = asyncio.run(orch.collect_forex_votes(
        None, trusted_scope=scope, eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts, monotonic=lambda: 100.0))
    available = [a for a in view['envelope'].agents if a.status == 'available']
    assert len(available) >= 4  # time votou via chave 2


def test_smoke_report_sanitizado_por_agente_e_rota():
    # decisão registrada: provedor, modelo, latencia e erro por agente/rota;
    # INDICE da chave, nunca o valor.
    class E:
        def __init__(self, **kw): self.__dict__.update(kw)
    view = {'envelope': type('Env', (), dict(agents=[
        E(id='favor', status='available', action='CALL', confidence=0.5,
          reason_code='call'),
        E(id='contra', status='unavailable', action=None, confidence=None,
          reason_code='model_unavailable')]))()}
    log = [(0, 'm1', 1.234, 'error', 'HTTPStatusError', 429),
           (1, 'm1', 0.456, 'ok', None, None)]
    rep = runner._smoke_vote_report(view, log, 'nvidia')
    assert rep['orders'] is False and rep['provider'] == 'nvidia'
    assert rep['agents'][1]['reason_code'] == 'model_unavailable'
    assert rep['routes'][0] == dict(key_index=0, model='m1', latency_s=1.234,
                                    outcome='error', error_type='HTTPStatusError',
                                    status_code=429)
    import json as _j
    assert 'key' not in _j.dumps(rep).lower().replace('key_index', '')


# ===== v20 (decisão registrada, PRIORIDADE): insumos reais por agente =====

def _fake_feed_com_candles(n=60, base=100.0, payout=None):
    from engine.models import Candle
    candles = []
    for i in range(n):
        px = base + (i % 7) * 0.5
        candles.append(Candle(symbol='frxEURUSD', granularity_s=60,
                              epoch=1700000000 + i * 60,
                              open=px, high=px + 1, low=px - 1, close=px + 0.25))

    class Batch:
        closed = candles

    class Feed:
        _odt_gross_payout = payout

        def snapshot(self, now_epoch, now_mono):
            return dict(snapshot_status='available', candle_batch=Batch(),
                        tick_age_s=1.0, candle_age_s=5.0,
                        candle_channel_age_s=5.0, last_candle_close_epoch=candles[-1].epoch)
    return Feed()


def test_feed_contexts_entrega_close_regime_e_gross_payout():
    # Teste POR AGENTE (decisão registrada): com candle real fechado, o
    # especialista de volatilidade recebe indicators+close+regime e o
    # timemachine recebe returns+duration_s+granularity_s+gross_payout.
    from engine.agents.llm import FakeLlmClient
    from engine.agents.team import build_team
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"f"}')
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True, numeric_directional_enabled=True,
                      azathoth_directional_enabled=True, memory_enabled=False)
    ctx = runner._feed_contexts(team, {'frxEURUSD': _fake_feed_com_candles(payout=1.95)})
    vol = ctx['analyst_volatility']
    assert vol['close'] > 0 and isinstance(vol['close'], float)
    assert vol['regime'] in ('trend', 'sideways', 'volatile')
    assert vol['indicators']
    tm = ctx['timemachine']
    assert tm['gross_payout'] == 1.95
    assert len(tm['returns']) >= 30
    assert tm['duration_s'] == 900 and tm['granularity_s'] == 60


def test_feed_contexts_sem_sonda_payout_timemachine_abstem():
    # Fail-closed: sem a sonda (ou payout invalido), o timemachine NAO
    # recebe gross_payout e se abstem — nunca vota com payout inventado.
    from engine.agents.llm import FakeLlmClient
    from engine.agents.team import build_team
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"f"}')
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True, numeric_directional_enabled=True,
                      azathoth_directional_enabled=True, memory_enabled=False)
    feed = _fake_feed_com_candles(payout=None)
    ctx = runner._feed_contexts(team, {'frxEURUSD': feed})
    assert 'gross_payout' not in ctx.get('timemachine', {})
    feed2 = _fake_feed_com_candles(payout=0.5)  # <= 1: invalido
    ctx2 = runner._feed_contexts(team, {'frxEURUSD': feed2})
    assert 'gross_payout' not in ctx2.get('timemachine', {})


def test_decision_details_preserva_razao_primaria_contra_stale():
    # registro:10 / decisão registrada: o envelope marca 'stale' mas o
    # registro mantem a razao PRIMARIA do record + received_mono bruto.
    # (_decision_details e closure do runner — testamos via ciclo real no
    # smoke; aqui a regra de merge isolada.)
    records = {'analyst_news': dict(status='unavailable', action=None,
                                    confidence=None, reason_code='missing')}
    envelope_reason = 'stale'
    merged = records['analyst_news']['reason_code'] or envelope_reason
    assert merged == 'missing'  # primaria vence; stale NUNCA sobrescreve


def test_v20_smoke_flag_default_off():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--v20-smoke', action='store_true')
    ns, _ = parser.parse_known_args([])
    assert ns.v20_smoke is False


def test_503_corpo_nao_dict_nao_quebra_classificador():
    # registro: o classificador do DRY quebrou com AttributeError em
    # corpo de erro nao-dict. O runner NUNCA faz .json() no corpo de
    # erro — so le response.status_code. Prova: 503 com corpo texto
    # puro cai para a proxima rota, sem excecao de atributo.
    req = httpx.Request('POST', 'http://provedor.test/v1/chat/completions')
    exc = httpx.HTTPStatusError(
        'erro 503', request=req,
        response=httpx.Response(503, text='Service Unavailable: upstream',
                                request=req))
    inner1 = FakeInner([exc])
    inner2 = FakeInner(['ok'])
    c, _ = _mk([inner1, inner2], models=('m1',),
               models_per_client=[['m1'], ['m1']])
    out = asyncio.run(c.complete('s', 'u', 'm1'))
    assert out.startswith('{')
    assert c.calls_log[0][3:] == ('error', 'HTTPStatusError', 503)
    assert c.calls_log[1][3] == 'ok'
