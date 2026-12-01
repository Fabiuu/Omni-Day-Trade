import asyncio
import scripts.aceite_1_live_demo as runner
from engine.agents.llm import HttpLlmClient


def _f(provs):
    cl = [HttpLlmClient(provider=p, api_key='k', base_url='http://x',
                        cache_enabled=False, max_tokens=512)
          for p in provs]
    f = runner._FailoverLlmClient(cl, ['m'] * len(cl), provider='+'.join(provs),
                                  models_per_client=[['m']] * len(cl),
                                  anel_papeis=True)
    f.route_providers = list(provs)
    return f


def test_default_off_ordem_identica(monkeypatch):
    monkeypatch.delenv('ODT_DEBATE_GROQ_PRIMEIRO', raising=False)
    f = _f(['nvidia', 'groq', 'gemini'])
    assert f._ordem_ki('multiround_debate') == f._ordem_ki_base('multiround_debate')


def test_flag_poe_groq_primeiro_so_no_debate(monkeypatch):
    monkeypatch.setenv('ODT_DEBATE_GROQ_PRIMEIRO', '1')
    f = _f(['nvidia', 'groq', 'gemini'])
    o = f._ordem_ki('multiround_debate')
    assert o[0] == 1 and sorted(o) == [0, 1, 2]
    for papel in ('favor', 'contra', 'synthesis', 'risk_debate'):
        assert f._ordem_ki(papel) == f._ordem_ki_base(papel)


def test_flag_sem_groq_na_cadeia_nao_muda(monkeypatch):
    monkeypatch.setenv('ODT_DEBATE_GROQ_PRIMEIRO', '1')
    f = _f(['nvidia', 'gemini'])
    assert f._ordem_ki('multiround_debate') == f._ordem_ki_base('multiround_debate')


def test_export_marca_falha_clara_finish_length(tmp_path):
    import json
    class _Ag:
        name = 'multiround_debate'
        model = 'm'
        last_latency_s = 1.0
        last_invalid_class = 'ValueError'
        last_invalid_provedor = dict(finish='length', completion_tokens=2048,
                                     reasoning_chars=7078)
    collected = {'records': {'multiround_debate': dict(
        status='unavailable', direction=None, confidence=None, rationale='',
        reason_code='invalid_response')}}
    runner._export_votes_jsonl(tmp_path, 'E:1:2', collected, agents=[_Ag()],
                               utc=lambda: 1760000000.0)
    v = json.loads((tmp_path / 'votes-utc-2025-10-09.jsonl').read_text()
                   .splitlines()[0])['votes']['multiround_debate']
    assert v['falha_clara'] == 'multiround_debate_finish_length'
    assert v['invalid_provedor']['reasoning_chars'] == 7078
