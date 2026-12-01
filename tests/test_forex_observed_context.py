from copy import deepcopy
from datetime import datetime,timezone
import json
import sqlite3
import pytest
from engine.data.forex_observed_context import ObservedIndicatorContext,audit_observed_indicators
from engine.jobs.forex_context_demo import run_context_demo
from engine.agents.team import build_team
from engine.agents.llm import FakeLlmClient
from test_forex_observed_indicators import populated,NOW
from test_forex_demo_host import fixture


def provider(feed,*,clock=None):
    agents,client,original=fixture();clock=clock or [NOW,100]
    saved=[]
    def base(symbol):
        if symbol!='frxEURUSD':return None
        packet=original(symbol);packet['timing']=dict(next_entry_ms=(NOW+30)*1000,candle_asof_ms=1)
        saved.append(deepcopy(packet['contexts']));return packet
    return ObservedIndicatorContext(base,feeds={'frxEURUSD':feed},utc_clock=lambda:clock[0],monotonic=lambda:clock[1]),saved


@pytest.mark.asyncio
async def test_provider_replaces_stale_indicators_without_touching_original_or_faking_news_payout():
    feed,_=populated();context,saved=provider(feed)
    packet=await context('frxEURUSD');contexts=packet['contexts']
    original=saved[0]
    assert contexts['analyst_technical']['indicators']!=original.get('analyst_technical',{}).get('indicators')
    assert contexts['favor']['indicators']==contexts['analyst_volatility']['indicators']
    assert contexts['analyst_news']==original['analyst_news']
    assert 'gross_payout' not in contexts.get('timemachine',{})
    assert packet['timing']['next_entry_ms']==(NOW+30)*1000
    assert packet['timing']['candle_asof_ms']==NOW*1000
    audit=audit_observed_indicators(contexts,symbol='frxEURUSD',now_ms=NOW*1000,now_mono=100)
    assert audit['status']=='observed_research_input_bound' and audit['research_only'] is True
    assert audit['source_authenticity_verified'] is audit['purchase_allowed'] is False


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['stale','digest','role','pair','clock'])
async def test_audit_refuses_stale_or_mutated_input_binding(mode):
    feed,_=populated();context,_=provider(feed);packet=await context('frxEURUSD');contexts=packet['contexts']
    at=NOW*1000;mono=100;symbol='frxEURUSD'
    if mode=='stale':at+=60001;mono+=60.001
    elif mode=='digest':contexts['analyst_technical']['observed_indicator_receipt']['digest']='0'*64
    elif mode=='role':contexts['favor']['indicators']['ema_20']=0
    elif mode=='pair':symbol='frxGBPUSD'
    else:mono=99
    result=audit_observed_indicators(contexts,symbol=symbol,now_ms=at,now_mono=mono)
    assert result['status']=='unavailable' and not result['purchase_allowed']


@pytest.mark.asyncio
async def test_stale_feed_after_base_wait_never_falls_back_to_old_context():
    feed,_=populated();clock=[NOW,100];_,_,original=fixture()
    async def base(symbol):
        clock[:]=[NOW+61,161];return original(symbol)
    context=ObservedIndicatorContext(base,feeds={'frxEURUSD':feed},utc_clock=lambda:clock[0],monotonic=lambda:clock[1])
    with pytest.raises(ValueError):await context('frxEURUSD')


@pytest.mark.asyncio
async def test_composed_numeric_collection_and_capture_keep_approved_zero(tmp_path):
    feed,_=populated();packet,_=provider(feed)
    client=FakeLlmClient('{"direction":"CALL","confidence":0.7,"rationale":"fixture model"}')
    agents=build_team(client,'fake',profile='forex_v1',directional_enabled=True,numeric_directional_enabled=True,memory_enabled=False)
    report=await run_context_demo(tmp_path,agents=agents,packet_provider=packet,
        clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,
        capture_observed_evidence=True,payout_total_config='1.75')
    with sqlite3.connect(report['db_path']) as con:
        result=json.loads(con.execute("SELECT payload FROM journal WHERE kind='forex_observed_collection'").fetchone()[0])
        assert result['indicator_evidence_audit']['status']=='observed_research_input_bound'
        assert result['indicator_evidence_audit']['original_indicator_receipt']['digest']
        assert 'analyst_technical' in result['records']
        assert result['records']['analyst_volatility']['status']=='unavailable'
        # v22t (assistente item 4; pre-aprovado decisão registrada): inputs
        # validos => abstain, nunca not_applicable
        assert result['records']['analyst_volatility']['reason_code']=='abstain'
        assert 'timemachine' in result['missing_directional_roles']
        assert result['source_ttl_verified'] is False and result['purchase_allowed'] is False
        assert con.execute('SELECT approved,payout FROM decisions').fetchone()==(0,0)
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0]==0
    assert len(client.calls)==6 and report['execution_allowed'] is False


@pytest.mark.asyncio
async def test_capture_rechecks_receipt_after_slow_collection(tmp_path):
    feed,_=populated();packet,_=provider(feed);clock=[NOW,100]
    class Slow(FakeLlmClient):
        async def complete(self,*args,**kwargs):
            result=await super().complete(*args,**kwargs)
            clock[:]=[NOW+61,161]
            return result
    client=Slow('{"direction":"CALL","confidence":0.7,"rationale":"slow fixture"}')
    agents=build_team(client,'fake',profile='forex_v1',directional_enabled=True,numeric_directional_enabled=True,memory_enabled=False)
    report=await run_context_demo(tmp_path,agents=agents,packet_provider=packet,
        clock=lambda:datetime.fromtimestamp(clock[0],timezone.utc),monotonic=lambda:clock[1],
        capture_observed_evidence=True,payout_total_config='1.75')
    with sqlite3.connect(report['db_path']) as con:
        result=json.loads(con.execute("SELECT payload FROM journal WHERE kind='forex_observed_collection'").fetchone()[0])
        assert result['indicator_evidence_audit']['status']=='unavailable'
        assert result['source_ttl_verified'] is False
        assert con.execute('SELECT approved FROM decisions').fetchone()[0]==0
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0]==0


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['real','duration','symbol'])
async def test_provider_rejects_non_demo_or_mismatched_scope(mode):
    feed,_=populated();_,_,original=fixture()
    def base(symbol):
        packet=original(symbol)
        if mode=='real':packet['trusted_scope']['environment']='real'
        elif mode=='duration':packet['candidate'].duration_s=60
        else:packet['trusted_scope']['symbol']='frxGBPUSD'
        return packet
    context=ObservedIndicatorContext(base,feeds={'frxEURUSD':feed},utc_clock=lambda:NOW,monotonic=lambda:100)
    with pytest.raises(ValueError,match='scope_required'):await context('frxEURUSD')
