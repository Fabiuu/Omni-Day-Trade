from copy import deepcopy
import json
import sqlite3
from datetime import datetime,timezone
import pytest
from engine.data.evidence_contract import assemble_evidence,news_evidence
from engine.data.forex_news_capture_audit import audit_news_evidence
from engine.jobs.forex_context_demo import run_context_demo
from test_forex_demo_host import fixture,NOW


def context():
    item=dict(source='federal_reserve',link='https://www.federalreserve.gov/newsevents/test.htm',
        title='fixture source data',published_epoch=NOW-100,fetched_at=NOW-10,
        attribution='fixture',sentiment=0,sentiment_method='not_scored')
    record=news_evidence(item,symbol='frxEURUSD',asset_class='forex')
    accepted=assemble_evidence([record],symbol='frxEURUSD',asset_class='forex',now=NOW)
    return dict(forex_news_packet=dict(news_items=[item],agent_evidence=accepted))


def audit(ctx=None,at=NOW):
    return audit_news_evidence(context() if ctx is None else ctx,symbol='frxEURUSD',now_ms=at*1000)


def test_existing_source_clocks_digest_and_research_boundary_not_extended():
    ctx=context();original=deepcopy(ctx);out=audit(ctx)
    assert out['status']=='research_evidence_accepted' and len(out['accepted'])==1
    row=out['accepted'][0]
    assert row['observed_at']==NOW-100 and row['fetched_at']==NOW-10
    assert row['valid_until']==NOW-100+21600 and row['research_only'] is True
    assert out['research_only'] is True and out['source_authenticity_verified'] is False
    assert out['execution_allowed'] is out['purchase_allowed'] is False
    assert ctx==original and out['expires_not_extended'] is True


@pytest.mark.parametrize('mode',['expired','collection_expired','digest','item','payload','wrong_scope','missing','duplicate','research_false','future'])
def test_invalid_news_cannot_become_fresh_by_capture(mode):
    ctx=context();at=NOW;record=ctx['forex_news_packet']['agent_evidence']['accepted'][0]
    if mode=='expired':at=record['valid_until']
    elif mode=='collection_expired':at=NOW+3591
    elif mode=='digest':record['digest']='0'*64
    elif mode=='item':ctx['forex_news_packet']['news_items'][0]['link']='https://example.invalid/other'
    elif mode=='payload':ctx['forex_news_packet']['news_items'][0]['title']='changed'
    elif mode=='wrong_scope':record['symbol']='frxGBPUSD'
    elif mode=='missing':ctx['forex_news_packet'].pop('agent_evidence')
    elif mode=='duplicate':ctx['forex_news_packet']['agent_evidence']['accepted']*=2
    elif mode=='research_false':record['research_only']=False
    else:record['fetched_at']=NOW+1
    out=audit(ctx,at=at)
    assert out['status']=='unavailable' and not out['purchase_allowed']
    assert not out['source_authenticity_verified']


@pytest.mark.asyncio
async def test_host_capture_rechecks_news_expiry_after_actual_model_wait(tmp_path):
    agents,client,original=fixture();clock=[NOW];provider_context=context()
    def packet(symbol):
        if symbol!='frxEURUSD':return None
        p=original(symbol);p['contexts']['analyst_news']=provider_context
        p['timing']=dict(next_entry_ms=(NOW+900)*1000,candle_asof_ms=NOW*1000)
        return p
    real=client.complete
    async def slow(*a,**kw):
        result=await real(*a,**kw);clock[0]=NOW+3591;return result
    client.complete=slow
    result=await run_context_demo(tmp_path,agents=agents,packet_provider=packet,
        clock=lambda:datetime.fromtimestamp(clock[0],timezone.utc),monotonic=lambda:100.,
        payout_total_config='1.75',capture_observed_evidence=True)
    with sqlite3.connect(result['db_path']) as con:
        captured=json.loads(con.execute("SELECT payload FROM journal WHERE kind='forex_observed_collection'").fetchone()[0])
        assert captured['news_evidence_audit']['status']=='unavailable'
        assert captured['news_evidence_audit']['rejected'][0]['reason']=='news_collection_expired'
        assert captured['source_ttl_verified'] is False and captured['purchase_allowed'] is False
        assert con.execute('SELECT approved FROM decisions').fetchone()[0]==0
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0]==0


@pytest.mark.asyncio
async def test_host_stores_research_source_audit_but_never_approves(tmp_path):
    agents,client,original=fixture()
    def packet(symbol):
        if symbol!='frxEURUSD':return None
        p=original(symbol);p['contexts']['analyst_news']=context();return p
    result=await run_context_demo(tmp_path,agents=agents,packet_provider=packet,
        clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,
        payout_total_config='1.75',capture_observed_evidence=True)
    with sqlite3.connect(result['db_path']) as con:
        captured=json.loads(con.execute("SELECT payload FROM journal WHERE kind='forex_observed_collection'").fetchone()[0])
        assert captured['news_evidence_audit']['status']=='research_evidence_accepted'
        assert captured['news_evidence_audit']['research_only'] is True
        assert captured['source_ttl_verified'] is False
        assert con.execute('SELECT approved FROM decisions').fetchone()[0]==0
