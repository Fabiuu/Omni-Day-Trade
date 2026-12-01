import json
from engine.bridge.pc_cloud_bridge import BridgeReceiver,LocalQueue
from engine.ops.coletor_fontes import collect
from engine.jobs.metric_context_cycle import drain_metric_context
N=1794088800;KEY=b'k'*32


def _vix_csv(value, now):
    # update1 (decisão registrada): formato FRED VIXCLS - termos CBOE revisados
    # em 2026-11-30 NAO permitem uso automatizado/terceiros.
    import datetime as _d
    dia = _d.datetime.fromtimestamp(now - 86400, _d.timezone.utc)
    return 'observation_date,VIXCLS\n%s,%s\n' % (
        dia.strftime('%Y-%m-%d'), value)


def feed(q,value,now):
    collect({'vix':lambda:_vix_csv(value,now)},q,KEY,now=now)


def test_old_evidence_revalidated_before_union_freshens_context(tmp_path):
    q=LocalQueue(tmp_path);clock=[N]
    rx=BridgeReceiver(KEY,tmp_path/'replay.db',now=lambda:clock[0]);out=tmp_path/'ctx.json'
    feed(q,10,N)
    first=drain_metric_context(q,rx,symbol='VIX',asset_class='index',output=out,now=N)
    expiry=max(r['valid_until'] for r in first['evidence']['accepted'])
    clock[0]=expiry+1;feed(q,75,clock[0])
    second=drain_metric_context(q,rx,symbol='VIX',asset_class='index',output=out,now=clock[0])
    assert all(r['valid_until']>clock[0] for r in second['evidence']['accepted'])
    assert [r['payload']['value'] for r in second['evidence']['accepted']]==[75.0]
