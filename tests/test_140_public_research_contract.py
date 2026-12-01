import pytest
from engine.data.public_research_contract import ResearchHistoryConfig,ResearchTickState,candle_request
from engine.data.current_public_contract import CurrentPublicConfig
from engine.data.current_public_stream import StreamStopped

def test_new_opt_in_contract_does_not_widen_old_pilot():
    assert candle_request(ResearchHistoryConfig())['count']==128
    with pytest.raises(ValueError):CurrentPublicConfig(count=128)

@pytest.mark.parametrize('n',[True,64,129,1000000])
def test_unbounded_history_rejected(n):
    with pytest.raises(ValueError):ResearchHistoryConfig(count=n)

def test_research_deadline_is_finite_and_idle_guard_remains():
    s=ResearchTickState();s.started_monotonic=0;s.check_idle(monotonic_now=601)
    with pytest.raises(StreamStopped,match='research_checkpoint'):s.check_idle(monotonic_now=7200)
    s=ResearchTickState();s.started_monotonic=0;s.last_received_monotonic=601
    with pytest.raises(StreamStopped,match='stale_stream'):s.check_idle(monotonic_now=612)
