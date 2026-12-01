import multiprocessing as mp
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pytest
from engine.data.provider_budget import ProviderBudget, ProviderBudgetError

NOW=1_800_000_000

def worker(path, prefix, queue):
    budget=ProviderBudget(path,clock=lambda:NOW,timeout_s=10)
    queue.put(sum(budget.reserve(f"{prefix}-{i}").allowed for i in range(40)))

def test_restart_and_101st_denial(tmp_path):
    path=tmp_path/'budget.db'
    first=ProviderBudget(path,clock=lambda:NOW)
    assert all(first.reserve(str(i)).allowed for i in range(100))
    restarted=ProviderBudget(path,clock=lambda:NOW)
    denied=restarted.reserve('101')
    assert not denied.allowed and denied.reason=='exhausted' and denied.remaining==0

def test_duplicate_is_not_permission_to_retry(tmp_path):
    budget=ProviderBudget(tmp_path/'b.db',clock=lambda:NOW)
    assert budget.reserve('same').allowed
    result=budget.reserve('same')
    assert not result.allowed and result.reason=='duplicate' and result.remaining==99

def test_exact_rolling_boundary(tmp_path):
    clock=[NOW]
    budget=ProviderBudget(tmp_path/'b.db',ceiling=1,clock=lambda:clock[0])
    assert budget.reserve('one').allowed
    clock[0]=NOW+86399
    assert not budget.reserve('two').allowed
    clock[0]=NOW+86400
    assert budget.reserve('three').allowed
    assert not budget.reserve('one').allowed  # old IDs never authorize another attempt

def test_backward_clock_is_persistent(tmp_path):
    path=tmp_path/'b.db'
    assert ProviderBudget(path,clock=lambda:NOW).reserve('one').allowed
    with pytest.raises(ProviderBudgetError,match='backward'):
        ProviderBudget(path,clock=lambda:NOW-1).reserve('two')
    assert ProviderBudget(path,clock=lambda:NOW).reserve('three').remaining==98

@pytest.mark.parametrize('value',[True,False,None,'123',float('nan'),float('inf'),-1,10**1000])
def test_bad_clocks_failclosed(tmp_path,value):
    budget=ProviderBudget(tmp_path/'b.db',clock=lambda:value)
    with pytest.raises(ProviderBudgetError): budget.reserve('bad')

@pytest.mark.parametrize('kwargs',[{'ceiling':101},{'ceiling':True},{'ceiling':0},{'window_s':86399},{'window_s':True},{'provider':'myfxbook;DROP TABLE x'},{'timeout_s':float('nan')}])
def test_bad_config(tmp_path,kwargs):
    with pytest.raises(ProviderBudgetError): ProviderBudget(tmp_path/'b.db',**kwargs)

def test_no_memory_database():
    with pytest.raises(ProviderBudgetError): ProviderBudget(':memory:')

@pytest.mark.parametrize('name',['', ' ', None,True,'x'*129])
def test_reservation_id_validation(tmp_path,name):
    with pytest.raises(ProviderBudgetError): ProviderBudget(tmp_path/'b.db').reserve(name)

def test_stored_configuration_cannot_be_changed(tmp_path):
    path=tmp_path/'b.db';ProviderBudget(path,ceiling=1)
    with pytest.raises(ProviderBudgetError,match='mismatch'): ProviderBudget(path,ceiling=100)
    with pytest.raises(ProviderBudgetError,match='mismatch'): ProviderBudget(path,ceiling=1,window_s=90000)

def test_thread_race(tmp_path):
    path=tmp_path/'b.db';budget=ProviderBudget(path,clock=lambda:NOW,timeout_s=10)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(lambda i:budget.reserve(str(i)),range(160)))
    assert sum(x.allowed for x in results)==100

def test_process_race(tmp_path):
    if 'fork' not in mp.get_all_start_methods(): pytest.skip('Linux fork concurrency check')
    path=str(tmp_path/'b.db');ProviderBudget(path,clock=lambda:NOW)
    ctx=mp.get_context('fork');queue=ctx.Queue()
    processes=[ctx.Process(target=worker,args=(path,str(i),queue)) for i in range(4)]
    try:
        for p in processes:p.start()
        counts=[queue.get(timeout=30) for _ in processes]
        for p in processes:p.join(timeout=30);assert p.exitcode==0
        assert sum(counts)==100
    finally:
        for p in processes:
            if p.is_alive():p.terminate();p.join()

def test_database_locked_failclosed_no_uncommitted_reservation(tmp_path):
    path=tmp_path/'b.db';budget=ProviderBudget(path,clock=lambda:NOW,timeout_s=0)
    conn=sqlite3.connect(path);conn.execute('BEGIN IMMEDIATE')
    try:
        with pytest.raises(ProviderBudgetError): budget.reserve('locked')
    finally:conn.rollback();conn.close()
    assert budget.reserve('locked').remaining==99

def test_failed_insert_rolls_back_and_keeps_prior_attempt(tmp_path):
    path=tmp_path/'b.db';budget=ProviderBudget(path,clock=lambda:NOW)
    assert budget.reserve('good').allowed
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TRIGGER reject_bad BEFORE INSERT ON provider_budget_attempts WHEN NEW.reservation_id='bad' BEGIN SELECT RAISE(ABORT,'test'); END")
    with pytest.raises(ProviderBudgetError):budget.reserve('bad')
    assert budget.reserve('after').remaining==98

def test_no_prune_or_refund_api(tmp_path):
    budget=ProviderBudget(tmp_path/'b.db')
    assert not any(hasattr(budget,name) for name in ('prune','reset','refund'))


SYNTHETIC_XML=b'<response error="false"><community-outlook><symbols><symbol><name>EURUSD</name><shortPercentage>55</shortPercentage><longPercentage>45</longPercentage><shortVolume>55</shortVolume><longVolume>45</longVolume><shortPositions>55</shortPositions><longPositions>45</longPositions><totalPositions>100</totalPositions><avgShortPrice>1.2</avgShortPrice><avgLongPrice>1.2</avgLongPrice></symbol></symbols></community-outlook></response>'

def test_offline_adapter_restart_uses_same_budget(tmp_path):
    from engine.data.myfxbook_sentiment import create_myfxbook_collector,MyfxbookRateLimitError
    path=tmp_path/'budget.db'
    for i in range(2):
        with sqlite3.connect(':memory:') as conn:
            budget=ProviderBudget(path,ceiling=2,clock=lambda:NOW)
            adapter=create_myfxbook_collector(conn,enabled=True,clock=lambda:NOW,persistent_budget=budget)
            result=adapter.parse_and_store(SYNTHETIC_XML,fetched_at=NOW)
            assert result.rate_limit_remaining==1-i
    with sqlite3.connect(':memory:') as conn:
        adapter=create_myfxbook_collector(conn,enabled=True,clock=lambda:NOW,persistent_budget=ProviderBudget(path,ceiling=2,clock=lambda:NOW))
        with pytest.raises(MyfxbookRateLimitError):adapter.parse_and_store(SYNTHETIC_XML,fetched_at=NOW)

def test_bad_xml_still_charged(tmp_path):
    from engine.data.myfxbook_sentiment import MyfxbookSentimentCollector,MyfxbookParseError,MyfxbookRateLimitError
    with sqlite3.connect(':memory:') as conn:
        budget=ProviderBudget(tmp_path/'b.db',ceiling=1,clock=lambda:NOW)
        adapter=MyfxbookSentimentCollector(conn,enabled=True,clock=lambda:NOW,persistent_budget=budget)
        with pytest.raises(MyfxbookParseError):adapter.parse_and_store(b'not xml',fetched_at=NOW)
        with pytest.raises(MyfxbookRateLimitError):adapter.parse_and_store(SYNTHETIC_XML,fetched_at=NOW)

def test_disabled_adapter_never_reserves(tmp_path):
    from engine.data.myfxbook_sentiment import MyfxbookSentimentCollector,MyfxbookDisabledError
    budget=ProviderBudget(tmp_path/'b.db',ceiling=1,clock=lambda:NOW)
    with sqlite3.connect(':memory:') as conn:
        adapter=MyfxbookSentimentCollector(conn,clock=lambda:NOW,persistent_budget=budget)
        with pytest.raises(MyfxbookDisabledError):adapter.parse_and_store(SYNTHETIC_XML,fetched_at=NOW)
    assert budget.reserve('still-free').allowed

def test_budget_lock_prevents_adapter_parse(tmp_path):
    from engine.data.myfxbook_sentiment import MyfxbookSentimentCollector,MyfxbookRateLimitError
    path=tmp_path/'b.db';budget=ProviderBudget(path,clock=lambda:NOW,timeout_s=0)
    with sqlite3.connect(':memory:') as conn:
        adapter=MyfxbookSentimentCollector(conn,enabled=True,clock=lambda:NOW,persistent_budget=budget)
        locked=sqlite3.connect(path);locked.execute('BEGIN IMMEDIATE')
        try:
            with pytest.raises(MyfxbookRateLimitError):adapter.parse_and_store(SYNTHETIC_XML,fetched_at=NOW)
            assert conn.execute('SELECT COUNT(*) FROM myfxbook_sentiment_snapshots').fetchone()[0]==0
        finally:locked.rollback();locked.close()
