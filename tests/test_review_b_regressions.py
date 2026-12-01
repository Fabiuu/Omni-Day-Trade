"""Review regressions. All network/keys fake; no real provider calls."""
import json, sqlite3, runpy
from pathlib import Path
import pytest
from engine.ops.http_fetchers import CreditBudget, FetchError, make_fetcher, default_fetchers
from engine.jobs.paper_calibration_cycle import calibration_from_memory
from engine.bridge.pc_cloud_bridge import BridgeReceiver, LocalQueue
from engine.jobs.metric_context_cycle import drain_metric_context
from engine.ops.coletor_fontes import collect


def test_corrupt_negative_budget_must_not_grant_capacity(tmp_path):
    p=tmp_path/'budget.json';p.write_text('{"2026-11": -100}')
    b=CreditBudget(p,1,clock=lambda:1794088800)
    with pytest.raises(FetchError):b.spend(1)


def test_failed_attempt_must_start_cooldown():
    calls=[]
    def net(*args):calls.append(1);raise FetchError('fake')
    f=make_fetcher('https://example.invalid/',transport=net,clock=lambda:1000)
    for _ in range(2):
        with pytest.raises(FetchError):f()
    assert len(calls)==1


def test_nested_provenance_must_not_count_as_proxy_scope():
    c=sqlite3.connect(':memory:')
    c.execute('CREATE TABLE agent_memory(vote_agent,vote_confidence,outcome,resolved_ts,scope,vote_approve)')
    scope=json.dumps(dict(provenance_class='different',registered_ts=1,note=dict(provenance_class='paper_price_proxy')))
    c.execute('INSERT INTO agent_memory VALUES (?,?,?,?,?,?)',('a',.9,'win',2,scope,1))
    assert calibration_from_memory(c,now=3)['considered']==0


def test_valid_compact_proxy_scope_is_not_silently_ignored():
    c=sqlite3.connect(':memory:')
    c.execute('CREATE TABLE agent_memory(vote_agent,vote_confidence,outcome,resolved_ts,scope,vote_approve)')
    scope=json.dumps(dict(provenance_class='paper_price_proxy',registered_ts=1),separators=(',',':'))
    c.execute('INSERT INTO agent_memory VALUES (?,?,?,?,?,?)',('a',.9,'win',2,scope,1))
    assert calibration_from_memory(c,now=3)['considered']==1


def test_bad_confidence_dropped_instead_of_crashing():
    c=sqlite3.connect(':memory:')
    c.execute('CREATE TABLE agent_memory(vote_agent,vote_confidence,outcome,resolved_ts,scope,vote_approve)')
    scope=json.dumps(dict(provenance_class='paper_price_proxy',registered_ts=1))
    c.execute('INSERT INTO agent_memory VALUES (?,?,?,?,?,?)',('a','bad','win',2,scope,1))
    out=calibration_from_memory(c,now=3)
    assert out['considered']==0 and out['dropped']==1


def test_retry_after_write_failure_preserves_accepted_evidence(tmp_path):
    seed=runpy.run_path('tests/test_metric_context_cycle.py');now=seed['NOW'];key=seed['KEY']
    q=LocalQueue(tmp_path)
    collect(seed['_fetchers'](),q,key,now=now)
    rx=BridgeReceiver(key,tmp_path/'replay.db',now=lambda:now)
    with pytest.raises(FileNotFoundError):
        drain_metric_context(q,rx,symbol='VIX',asset_class='index',output=tmp_path/'missing'/'ctx.json',now=now)
    out=drain_metric_context(q,rx,symbol='VIX',asset_class='index',output=tmp_path/'ctx.json',now=now)
    assert out['evidence']['accepted']
