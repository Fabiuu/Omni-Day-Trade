import importlib,json
from pathlib import Path
from engine.bridge.pc_cloud_bridge import BridgeReceiver,LocalQueue
from engine.ops.coletor_fontes import collect
m=importlib.import_module('engine.jobs.metric_context_cycle')
N=1794088800;KEY=b'k'*32


def _vix_csv(value, now):
    # update1 (decisão registrada): formato FRED VIXCLS - termos CBOE revisados
    # em 2026-11-30 NAO permitem uso automatizado/terceiros.
    import datetime as _d
    dia = _d.datetime.fromtimestamp(now - 86400, _d.timezone.utc)
    return 'observation_date,VIXCLS\n%s,%s\n' % (
        dia.strftime('%Y-%m-%d'), value)


def feed(q,value):
    return collect({'vix':lambda:_vix_csv(value,N)},q,KEY,now=N)


def test_interleaved_drains_do_not_lose_other_writer_accepted_evidence(tmp_path,monkeypatch):
    output=tmp_path/'shared.json'
    qs=[];rs=[]
    for i,value in enumerate((10,25,75)):
        d=tmp_path/str(i);d.mkdir();q=LocalQueue(d);feed(q,value);qs.append(q)
        rs.append(BridgeReceiver(KEY,d/'replay.db',now=lambda:N))
    m.drain_metric_context(qs[0],rs[0],symbol='VIX',asset_class='index',output=output,now=N)
    original=m.assemble_evidence;entered=[]
    def interleave(records,**kw):
        if not entered:
            entered.append(True)
            m.drain_metric_context(qs[2],rs[2],symbol='VIX',asset_class='index',output=output,now=N)
        return original(records,**kw)
    monkeypatch.setattr(m,'assemble_evidence',interleave)
    m.drain_metric_context(qs[1],rs[1],symbol='VIX',asset_class='index',output=output,now=N)
    values=[r['payload']['value'] for r in json.loads(output.read_text())['evidence']['accepted']]
    assert 25 in values and 75 in values
