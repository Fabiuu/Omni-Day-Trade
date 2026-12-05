import copy
import json
import sqlite3
from datetime import datetime,timezone
from decimal import Decimal
import pytest
from engine.jobs.forex_demo_host import run_forex_demo
from engine.application.forex_decision_quote import _decision
from engine.application.forex_collection_materializer import ObservedForexCapture
from test_forex_demo_host import fixture,NOW


def rows(path):
    con=sqlite3.connect(path)
    return con,[json.loads(r[0]) for r in con.execute("SELECT payload FROM journal WHERE kind='forex_observed_collection' ORDER BY rowid")]


@pytest.mark.asyncio
async def test_actual_collection_receipts_local_ids_and_unverified_no_buy(tmp_path):
    agents,client,packet=fixture();original=[]
    def provider(symbol):
        p=packet(symbol);original.append(copy.deepcopy(p['trusted_scope']));return p
    result=await run_forex_demo(tmp_path,agents=agents,packet_provider=provider,
        clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,
        capture_observed_evidence=True,observed_evidence_factory=ObservedForexCapture)
    con,captures=rows(result['db_path'])
    try:
        assert len(client.calls)==18 and len(captures)==3
        assert con.execute('SELECT count(*) FROM signals').fetchone()[0]==3
        assert con.execute('SELECT count(*) FROM decisions').fetchone()[0]==3
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0]==0
        for item,source in zip(captures,original):
            did=int(item['scope']['decision_id']);sid=int(item['scope']['signal_id'])
            stored=con.execute('SELECT signal_id,duration_s,approved,stake,payout FROM decisions WHERE id=?',(did,)).fetchone()
            assert stored==(sid,900,0,1,0)
            assert item['original_scope']==source
            assert item['records'] and all(r['scope']==item['scope'] for r in item['records'].values())
            assert len(item['available_roles'])==6
            assert len(item['received_mono'])==6
            assert not item['source_ttl_verified'] and item['source_eligibility']=='unverified'
            assert not item['execution_allowed'] and not item['purchase_allowed'] and item['orders_sent']==0
            assert not item['account_identity_verified'] and item['environment']=='demo'
            assert len(item['receipt_digest'])==64 and item['input_digests']
            with pytest.raises(Exception):_decision(con,did,stake_usd=Decimal('1'))
        assert not result['execution_allowed']
    finally:con.close()


@pytest.mark.asyncio
async def test_default_off_no_materialized_rows_or_new_capture_module_import(tmp_path,monkeypatch):
    import builtins
    original=builtins.__import__
    def guarded(name,*a,**kw):
        if name=='engine.application.forex_collection_materializer':raise AssertionError('off import')
        return original(name,*a,**kw)
    agents,client,packet=fixture();monkeypatch.setattr(builtins,'__import__',guarded)
    result=await run_forex_demo(tmp_path,agents=agents,packet_provider=packet,
        clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.)
    con,captures=rows(result['db_path'])
    try:
        assert captures==[] and con.execute('SELECT count(*) FROM signals').fetchone()[0]==0
        assert con.execute('SELECT count(*) FROM decisions').fetchone()[0]==0
    finally:con.close()


@pytest.mark.asyncio
async def test_reopen_never_reuses_local_decision_ids_or_approves(tmp_path):
    ids=[]
    for _ in range(2):
        agents,client,packet=fixture()
        result=await run_forex_demo(tmp_path,agents=agents,packet_provider=packet,
            clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,capture_observed_evidence=True,observed_evidence_factory=ObservedForexCapture)
    con,captures=rows(result['db_path'])
    try:
        ids=[item['scope']['decision_id'] for item in captures]
        assert len(ids)==6 and len(set(ids))==6
        assert con.execute('SELECT sum(approved) FROM decisions').fetchone()[0]==0
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0]==0
    finally:con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('bad',[True,False])
async def test_real_scope_or_boolean_flag_refused_before_collection(tmp_path,bad):
    agents,client,packet=fixture()
    def provider(symbol):
        p=packet(symbol);p['trusted_scope']['environment']='real';return p
    with pytest.raises(ValueError):
        await run_forex_demo(tmp_path,agents=agents,packet_provider=provider if bad else packet,
            capture_observed_evidence=True if bad else 1,observed_evidence_factory=ObservedForexCapture)
    assert client.calls==[]


@pytest.mark.asyncio
async def test_callback_does_not_turn_stale_final_or_missing_roles_into_approval(tmp_path):
    agents,client,packet=fixture()
    def provider(symbol):
        p=packet(symbol);p['timing']['next_entry_ms']=NOW*1000+30000;return p
    result=await run_forex_demo(tmp_path,agents=agents,packet_provider=provider,
        clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,capture_observed_evidence=True,observed_evidence_factory=ObservedForexCapture)
    con,captures=rows(result['db_path'])
    try:
        assert len(captures)==3 and all(item['phase']=='final' for item in captures)
        assert all(item['reason']=='NO_TRADE_QUORUM' for item in captures)
        assert all(item['source_ttl_verified'] is False for item in captures)
        assert con.execute('SELECT sum(approved) FROM decisions').fetchone()[0]==0
    finally:con.close()
