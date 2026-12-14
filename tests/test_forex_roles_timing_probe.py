import time
import pytest
from engine.agents.llm import FakeLlmClient
from engine.agents import forex_role_pipeline as pipeline
from scripts.forex_roles_timing_probe import run_roles_probe


@pytest.mark.asyncio
async def test_roles_probe_measures_nine_directional_and_two_readings():
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"fixture"}')
    guard, atlas = pipeline.tokei_context, pipeline.atlas_context
    report = await run_roles_probe(client, 'fake', cycles=2, clock=time.monotonic)
    assert report['orders'] == 0
    assert report['live_trading'] is False
    assert report['input_data_synthetic'] is True
    assert report['participants'] == 11
    assert report['directional_agents'] == 9
    assert report['reading_agents'] == 2
    assert report['cycle']['n'] == 2
    assert report['status_counts']['entry_timer'] == {'reading_available': 2}
    assert report['status_counts']['analyst_context_score'] == {'reading_available': 2}
    assert report['status_counts']['analyst_volatility'] == {'unavailable': 2}
    assert all(row['directional_records'] == 9 for row in report['records'])
    # v22t (assistente item 4; pre-aprovado decisão registrada): inputs
    # validos => abstain, nunca not_applicable
    assert all(row['status']['analyst_volatility']['reason'] == 'abstain' for row in report['records'])
    assert len(client.calls) == 12
    assert all(metric['n'] == 2 for metric in report['per_agent'].values())
    assert pipeline.tokei_context is guard
    assert pipeline.atlas_context is atlas


@pytest.mark.asyncio
async def test_empty_collection_reports_zero_votes_and_no_timing_sample(monkeypatch):
    from engine.orchestrator import Orchestrator

    async def no_records(*args, **kwargs):
        return dict(block_new_entries=False, role_readings={}, records={})

    monkeypatch.setattr(Orchestrator, 'collect_forex_votes', no_records)
    client = FakeLlmClient()
    report = await run_roles_probe(client, 'fake', cycles=1, clock=time.monotonic)
    assert not client.calls
    assert report['records'][0]['directional_records'] == 0
    assert report['vote_counts'] == dict.fromkeys(report['per_agent'], 0)
    for name, sample in report['per_agent'].items():
        assert sample == dict(n=0, p50_s=None, p95_s=None, max_s=None,
                              reason='no_timing_samples')
        assert report['status_counts'][name] == {'missing': 1}


@pytest.mark.asyncio
async def test_counts_only_available_directional_votes_and_preserves_agent_error(monkeypatch):
    from engine.orchestrator import Orchestrator

    async def some_records(*args, **kwargs):
        return dict(block_new_entries=False, role_readings={}, records={
            'synthesis': dict(status='available', action='CALL', reason_code='call'),
            'favor': dict(status='unavailable', action=None, reason_code='agent_error'),
            'contra': dict(status='unavailable', action=None, reason_code='abstain'),
        })

    monkeypatch.setattr(Orchestrator, 'collect_forex_votes', some_records)
    report = await run_roles_probe(FakeLlmClient(), 'fake', cycles=2, clock=time.monotonic)
    assert report['vote_counts'] == dict(dict.fromkeys(report['per_agent'], 0), synthesis=2)
    assert report['status_counts']['favor'] == {'unavailable': 2}
    assert all(row['status']['favor']['reason'] == 'agent_error' for row in report['records'])
    assert report['per_agent']['synthesis']['reason'] == 'no_timing_samples'
