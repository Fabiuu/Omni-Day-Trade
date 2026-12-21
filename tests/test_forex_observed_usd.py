from datetime import datetime,timezone
import hashlib,json,sqlite3
import pytest
from engine.data.forex_observed_usd import ObservedUsdProxy,audit_observed_usd
from engine.data.usd_proxy import FRX_PAIRS,usd_proxy_context
from engine.data.forex_public_feed import PAIRS
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112 as _UNI
from engine.data.forex_proposal import ALLOWED_PAIRS as _ORDER_PAIRS
from engine.jobs.forex_context_demo import run_context_demo
from test_ff_calendar import Clock,runtime,row
from test_forex_demo_host import fixture


def prices(epoch,factor=1.):
    values=(1.1,150.,1.25,1.35,.9)
    return {pair:dict(epoch=epoch,close=value*factor) for pair,value in zip(FRX_PAIRS,values)}


def setup():
    clock=Clock();clock.mono=100.
    owner=ObservedUsdProxy(utc_clock=lambda:clock.utc,monotonic=lambda:clock.mono)
    previous=prices(clock.utc-60);current=prices(clock.utc,1.001)
    owner.ingest(previous,received_epoch=clock.utc,received_mono=clock.mono)
    owner.ingest(current,received_epoch=clock.utc,received_mono=clock.mono)
    return owner,clock,previous,current


def test_exact_existing_calculation_full_basket_bound_to_ingress_and_no_order_pair_expansion():
    owner,clock,previous,current=setup();receipt=owner.snapshot();data=json.loads(receipt.canonical_json)
    assert data['usd_context']==usd_proxy_context(previous,current)
    assert set(data['snapshots'][0]['prices'])==set(FRX_PAIRS)
    # universo25 (decisao #8, engine/data/forex_public_feed.py): o FEED publico
    # observa o universo do motor (forex_universe_20261112); a guarda deste
    # teste e anti-expansao de ORDEM: ordens seguem restritas aos 3 pares.
    assert len(FRX_PAIRS)==5 and set(PAIRS)==set(_UNI)
    assert set(_ORDER_PAIRS)==set(_UNI)  # proposal nos 25 (issue 8)
    assert receipt.digest==hashlib.sha256(receipt.canonical_json.encode()).hexdigest()
    assert data['source_provider']=='pending_selection' and data['research_only'] is True
    assert data['source_authenticity_verified'] is receipt.purchase_allowed is False
    result=audit_observed_usd(owner(),now_ms=int(clock.utc*1000),now_mono=clock.mono)
    assert result['status']=='observed_research_usd_bound'
    previous['frxEURUSD']['close']=9
    assert json.loads(owner.snapshot().canonical_json)['snapshots'][0]['prices']['frxEURUSD']['close']==1.1
    assert all(not hasattr(owner,n) for n in ('buy','authorize','request','ws','execute'))


@pytest.mark.parametrize('mode',['missing','extra','mixed','nonfinite','future','stale','bool','duplicate'])
def test_invalid_basket_latches_instead_of_reusing_cached_good_input(mode):
    owner,clock,previous,current=setup();candidate=prices(clock.utc+1)
    if mode=='missing':candidate.pop(FRX_PAIRS[-1])
    elif mode=='extra':candidate['R_100']=dict(epoch=clock.utc+1,close=1.)
    elif mode=='mixed':candidate[FRX_PAIRS[0]]['epoch']+=.5
    elif mode=='nonfinite':candidate[FRX_PAIRS[0]]['close']=float('inf')
    elif mode=='stale':candidate=prices(clock.utc-121)
    elif mode=='bool':candidate[FRX_PAIRS[0]]['close']=True
    elif mode=='duplicate':candidate=current
    if mode!='future':clock.advance(1)
    with pytest.raises(ValueError):owner.ingest(candidate,received_epoch=clock.utc,received_mono=clock.mono)
    with pytest.raises(ValueError):owner.snapshot()


@pytest.mark.parametrize('mode',['stale','utc','mono','return','digest','price'])
def test_audit_refuses_expired_or_mutated_context(mode):
    owner,clock,previous,current=setup();context=owner()
    if mode=='stale':clock.advance(121)
    elif mode=='utc':clock.utc-=1
    elif mode=='mono':clock.mono-=1
    elif mode=='return':context['return']=0.5
    elif mode=='digest':context['observed_usd_receipt']['digest']='0'*64
    else:
        raw=json.loads(context['observed_usd_receipt']['canonical_json']);raw['snapshots'][0]['prices'][FRX_PAIRS[0]]['close']=9
        context['observed_usd_receipt']['canonical_json']=json.dumps(raw)
    result=audit_observed_usd(context,now_ms=int(clock.utc*1000),now_mono=clock.mono)
    assert result['status']=='unavailable' and result['purchase_allowed'] is False


def test_two_snapshots_required_no_partial_proxy():
    clock=Clock();owner=ObservedUsdProxy(utc_clock=lambda:clock.utc,monotonic=lambda:clock.mono)
    owner.ingest(prices(clock.utc),received_epoch=clock.utc,received_mono=clock.mono)
    with pytest.raises(ValueError,match='two_observed'):owner()


@pytest.mark.asyncio
@pytest.mark.parametrize('slow',[False,True])
async def test_host_post_model_usd_binding_stays_no_buy(tmp_path,slow):
    owner,clock,_,_=setup();calendar,ffclock,http=runtime()
    http.body=json.dumps([row(date='2026-11-19T06:00:00-05:00')])
    agents,client,original=fixture()
    def packet(symbol):
        if symbol!='frxEURUSD':return None
        p=original(symbol);p['timing']=dict(next_entry_ms=int(clock.utc*1000)+900000,candle_asof_ms=int(clock.utc*1000));return p
    complete=client.complete
    async def model(*args,**kw):
        result=await complete(*args,**kw)
        if slow:clock.advance(121)
        return result
    client.complete=model
    result=await run_context_demo(tmp_path,agents=agents,packet_provider=packet,roles_enabled=True,
        calendar_runtime=calendar,broker_status=lambda _:True,usd_context_provider=owner,
        clock=lambda:datetime.fromtimestamp(clock.utc,timezone.utc),monotonic=lambda:clock.mono,
        payout_total_config='1.75',capture_observed_evidence=True)
    with sqlite3.connect(result['db_path']) as con:
        captured=json.loads(con.execute("SELECT payload FROM journal WHERE kind='forex_observed_collection'").fetchone()[0])
        assert captured['usd_evidence_audit']['status']==('unavailable' if slow else 'observed_research_usd_bound')
        assert captured['source_ttl_verified'] is captured['account_identity_verified'] is False
        assert con.execute('SELECT approved,payout FROM decisions').fetchone()==(0,0)
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0]==0
    assert len(client.calls)==(5 if slow else 6) and result['execution_allowed'] is False
    # Existing vote freshness invalidates synthesis before the last debater in the slow fixture.
    if slow:assert captured['records']['contra']['status']=='unavailable'
