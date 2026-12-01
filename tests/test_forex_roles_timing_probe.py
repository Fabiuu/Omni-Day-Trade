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
