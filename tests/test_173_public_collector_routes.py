import csv,io
from urllib.parse import urlsplit,parse_qs
from engine.ops.http_fetchers import default_fetchers
from engine.ops.coletor_fontes import collect,SRC_VIX
from engine.bridge.pc_cloud_bridge import LocalQueue


def test_current_public_route_is_vix_without_old_redirect():
    # update1 (decisão registrada): rota VIX agora e FRED VIXCLS - termos CBOE
    # (revisao 2026-11-30) NAO permitem uso automatizado/terceiros.
    seen=[]
    def net(url,*args):seen.append(url);return b'observation_date,VIXCLS\n'
    fs=default_fetchers(transport=net)
    fs['vix']()
    assert seen[0]==SRC_VIX=='https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS'


def test_source_with_only_expired_rows_not_hidden_by_other_success(tmp_path):
    now=1794098569
    # Most recent Friday period label Nov6 has expired under the unchanged
    # 48h macro TTL at Sunday00:42UTC. Do not silently extend data freshness.
    vix='observation_date,VIXCLS\n2026-11-06,20\n'
    q=LocalQueue(tmp_path)
    out=collect({'vix':lambda:vix},q,b'k'*32,now=now)
    assert out['accepted']==0
    assert out.get('skipped_expired')==1
    assert out['failed']['vix']=='ValueError'
