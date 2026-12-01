import json,runpy
from pathlib import Path
import pytest
from engine.bridge.pc_cloud_bridge import BridgeReceiver,LocalQueue
from engine.jobs.metric_context_cycle import drain_metric_context
from engine.ops.coletor_fontes import collect


def test_ack_failure_retry_does_not_replace_good_context_with_empty(tmp_path,monkeypatch):
    seed=runpy.run_path('tests/test_metric_context_cycle.py');now=seed['NOW'];key=seed['KEY']
    q=LocalQueue(tmp_path);collect(seed['_fetchers'](),q,key,now=now)
    rx=BridgeReceiver(key,tmp_path/'replay.db',now=lambda:now)
    output=tmp_path/'ctx.json';ack=q.ack
    def broken(ids):raise OSError('fake_ack_crash')
    monkeypatch.setattr(q,'ack',broken)
    with pytest.raises(OSError):
        drain_metric_context(q,rx,symbol='VIX',asset_class='index',output=output,now=now)
    first=json.loads(output.read_text());assert first['evidence']['accepted']
    monkeypatch.setattr(q,'ack',ack)
    drain_metric_context(q,rx,symbol='VIX',asset_class='index',output=output,now=now)
    second=json.loads(output.read_text())
    assert second['evidence']['accepted']==first['evidence']['accepted']
