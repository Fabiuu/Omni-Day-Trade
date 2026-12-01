"""Bridge only. Tie/quorum/margin cases stay in test_forex_directional_selection.py."""
import json,sqlite3
from types import SimpleNamespace
import pytest
from engine.orchestrator import Orchestrator
from engine.agents.base import DirectionalAgent
from engine.agents.llm import FakeLlmClient
from engine.agents.directional_contract import AGENT_IDS
from test_directional_selection import S,record
from test_forex_directional_selection import forex


@pytest.mark.asyncio
async def test_eleven_one_hold_absent_journal_reason_and_existing_selector():
    orch=Orchestrator.__new__(Orchestrator)
    orch.conn=sqlite3.connect(':memory:')
    orch.conn.execute('CREATE TABLE journal(ts,kind,payload)')
    a=DirectionalAgent(SimpleNamespace(name='risk_debate'),FakeLlmClient('{"direction":"HOLD","confidence":0.7,"rationale":"fixture"}'),'fake',system_prompt='CALL/PUT',source_keys=('indicators',),memory_enabled=False)
    view=await a.analyze_direction(None,{'indicators':{'rsi':50}})
    assert view['status']=='unavailable' and view['reason_code']=='invalid_response'
    records={k:record('CALL') for k in AGENT_IDS}
    records['risk_debate']=dict(scope=dict(S),status=view['status'],action=view['direction'],confidence=view['confidence'],reason_code=view['reason_code'])
    collected=dict(records=records,received_mono={k:100 for k in records},envelope='untrusted-unused')
    before=json.dumps(collected,sort_keys=True)
    result=orch.select_forex_votes(collected,trusted_scope=dict(S),eligible_symbols=frozenset(['frxEURUSD']),now_mono=100,weight_would_be={'favor':1.8})
    assert result==forex(records)
    assert json.dumps(collected,sort_keys=True)==before
    kind,payload=orch.conn.execute('SELECT kind,payload FROM journal').fetchone();payload=json.loads(payload)
    assert kind=='forex_directional_decision' and payload['result']==result.result==payload['reason']
    assert payload['execution_allowed'] is False and payload['weight_learning'] is False
    assert len(payload['votes'])==11 and sum(r['status']=='available' for r in payload['votes'])==10
    missing=next(r for r in payload['votes'] if r['agent']=='risk_debate')
    assert missing['status']=='unavailable' and missing['action'] is None and missing['reason_code']=='invalid_response'
    assert all(r['weight_effective']==1.0 for r in payload['votes'])
    assert payload['votes'][0]['weight_would_be']==1.8 and missing['weight_would_be'] is None


@pytest.mark.parametrize('value',[{'favor':True},{'favor':float('nan')},{'favor':float('inf')},{'favor':.49},{'x':1.0},[]])
def test_invalid_diagnostic_no_log(value):
    orch=Orchestrator.__new__(Orchestrator);orch.conn=None
    with pytest.raises(ValueError,match='invalid_weight_diagnostic'):
        orch.select_forex_votes({},trusted_scope=dict(S),eligible_symbols=frozenset(['frxEURUSD']),now_mono=100,weight_would_be=value)
