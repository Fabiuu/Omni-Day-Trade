"""Fresh-process durable memory proof; offline fixture, not host acceptance."""
import json
import os
from pathlib import Path
import subprocess
import sys


def test_forex_memory_package_survives_fresh_interpreter(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    child = r'''
import json,sqlite3,sys
from engine.agents.memory_ledger import MemoryLedger
from engine.agents.memory_context import MemoryContextBuilder
path,phase=sys.argv[1:]
conn=sqlite3.connect(path)
ledger=MemoryLedger(conn,clock=lambda:200)
scope=dict(broker='deriv',product='options',contract_family='rise_fall',asset_class='forex',symbol='frxEURUSD',environment='demo',duration_s=900,granularity_s=60,provenance_class='demo_analysis')
if phase=='write':
    ledger.capture_decision(operation_id='durable-forex',scope=scope,snapshot={'direction':'CALL','fixture':True},votes=[{'agent_id':'favor','approve':True,'confidence':.7}],decided_ts=100)
    ledger.bind_operation_account(operation_id='durable-forex',account_ref='fixture-demo-partition',environment='demo',source='offline_test')
builder=MemoryContextBuilder(ledger,account_ref='fixture-demo-partition')
pkg=builder.package(role='favor',scope=scope,decision_id='next',as_of=300)
wrong=MemoryContextBuilder(ledger,account_ref='other-fixture-partition').package(role='favor',scope=scope,decision_id='other',as_of=300)
print(json.dumps({'package':pkg,'wrong_count':wrong['features']['decisions_in_scope'],'stats':ledger.stats(),'integrity':conn.execute('PRAGMA integrity_check').fetchone()[0]}))
conn.close()
'''
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join([str(repo), env.get('PYTHONPATH', '')])
    def run(phase):
        result = subprocess.run([sys.executable, '-c', child, str(tmp_path/'memory.sqlite'), phase],
                                cwd=repo, env=env, capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    original = run('write')
    restored = run('read')
    assert original['package']['features']['decisions_in_scope'] == 1
    assert original['package']['recent_decisions']
    assert restored['package'] == original['package']
    assert restored['stats'] == original['stats']
    assert original['wrong_count'] == restored['wrong_count'] == 0
    assert original['integrity'] == restored['integrity'] == 'ok'
