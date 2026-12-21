import asyncio
import json
import scripts.aceite_1_live_demo as runner
from engine.agents.llm import HttpLlmClient


def _f(provs, clients=None):
    cl = clients or [HttpLlmClient(provider=p, api_key='k', base_url='http://x',
                                   cache_enabled=False, max_tokens=512)
                     for p in provs]
    f = runner._FailoverLlmClient(cl, ['m'] * len(cl), provider='+'.join(provs),
                                  models_per_client=[['m']] * len(cl),
                                  anel_papeis=True)
    f.route_providers = list(provs)
    return f


class _Lento:
    async def complete(self, system, user, model):
        await asyncio.sleep(5)
        return 'x'


class _Ok:
    async def complete(self, system, user, model):
        return '{"ok":1}'


def test_default_off_ordem_identica(monkeypatch):
    monkeypatch.delenv('ODT_SINTESE_RAPIDA_PRIMEIRO', raising=False)
    f = _f(['nvidia', 'groq', 'gemini'])
    assert f._ordem_ki('synthesis') == f._ordem_ki_base('synthesis')


def test_flag_poe_groq_gemini_primeiro_so_na_sintese(monkeypatch):
    monkeypatch.setenv('ODT_SINTESE_RAPIDA_PRIMEIRO', '1')
    f = _f(['nvidia', 'groq', 'gemini'])
    o = f._ordem_ki('synthesis')
    assert o[-1] == 0 and sorted(o) == [0, 1, 2]
    for papel in ('favor', 'contra', 'risk_debate', 'analyst_news'):
        assert f._ordem_ki(papel) == f._ordem_ki_base(papel)


def test_timeout_rota_so_na_sintese_e_so_com_env(monkeypatch):
    monkeypatch.delenv('ODT_SINTESE_TIMEOUT_ROTA_S', raising=False)
    assert runner._FailoverLlmClient._timeout_rota_s('synthesis') is None
    monkeypatch.setenv('ODT_SINTESE_TIMEOUT_ROTA_S', '8')
    assert runner._FailoverLlmClient._timeout_rota_s('synthesis') == 8.0
    assert runner._FailoverLlmClient._timeout_rota_s('favor') is None
    monkeypatch.setenv('ODT_SINTESE_TIMEOUT_ROTA_S', 'abc')
    assert runner._FailoverLlmClient._timeout_rota_s('synthesis') is None


def test_rota_lenta_estoura_e_cai_na_proxima_com_tempos(monkeypatch):
    monkeypatch.setenv('ODT_SINTESE_TIMEOUT_ROTA_S', '0.5')
    f = _f(['nvidia', 'gemini'], clients=[_Ok(), _Ok()])
    _o = f._ordem_ki('synthesis')
    f._clients[_o[0]] = _Lento()
    r = asyncio.run(f.complete('s', 'u', 'm', agent='synthesis'))
    assert r == '{"ok":1}'
    assert [x[3] for x in f.calls_log] == ['error', 'ok']
    assert f.calls_log[0][4] in ('TimeoutError',)
    assert len(f.calls_t) == len(f.calls_log) == 2
    assert 0.4 <= f.calls_t[0][1] - f.calls_t[0][0] <= 2.0
    assert f.rota_real_por_papel() == {'synthesis': f.route_providers[_o[1]] + '/m'}


def test_sem_env_nao_ha_teto_extra(monkeypatch):
    monkeypatch.delenv('ODT_SINTESE_TIMEOUT_ROTA_S', raising=False)
    f = _f(['gemini'], clients=[_Ok()])
    assert asyncio.run(f.complete('s', 'u', 'm', agent='synthesis'))
    assert len(f.calls_t) == 1


def test_quorum_dir_telemetria():
    recs = {k: dict(status='available', action='CALL') for k in
            ('analyst_news', 'multiround_debate', 'risk_debate')}
    recs['analyst_technical'] = dict(status='unavailable', action=None)
    recs['analyst_volatility'] = dict(status='available', action='PUT')
    assert runner._quorum_dir_telemetria(recs) == 4  # frente 1: volatilidade conta
    assert runner._quorum_dir_telemetria(None) == 0


def test_export_grava_rota_real_do_voto(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_SINTESE_TIMEOUT_ROTA_S', '0.5')
    monkeypatch.setenv('ODT_SINTESE_RAPIDA_PRIMEIRO', '0')
    f = _f(['nvidia', 'gemini'], clients=[_Ok(), _Ok()])
    _o = f._ordem_ki('synthesis')
    f._clients[_o[0]] = _Lento()
    asyncio.run(f.complete('s', 'u', 'm', agent='synthesis'))

    class _Cl:
        inner = f

    class _Ag:
        name = 'synthesis'
        model = 'nvidia/x'
        last_latency_s = 1.0
        client = _Cl()
    collected = {'records': {'synthesis': dict(
        status='available', action='PUT', confidence=0.3, rationale='',
        reason_code='put')}}
    runner._export_votes_jsonl(tmp_path, 'E:1:2', collected, agents=[_Ag()],
                               utc=lambda: 1760000000.0)
    v = json.loads((tmp_path / 'votes-utc-2025-10-09.jsonl').read_text()
                   .splitlines()[0])['votes']['synthesis']
    assert v['model'] == 'nvidia/x' and v['rota_real'] == f.route_providers[_o[1]] + '/m'
