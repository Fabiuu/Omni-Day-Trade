import asyncio,json
import pytest
import scripts.aceite_1_live_demo as runner
import test_aceite1_fixes_driver as fixes
from test_v22f_coleta_ancorada import _FeedComLag,_le_cycle_log

@pytest.mark.asyncio
async def test_driver_smoke_unconfirmed_finishes_after_one_skip(tmp_path,monkeypatch,capsys):
    holder={};clock={'t':1000738.5};stop={'stop':False}
    kw=fixes._integration_kwargs(tmp_path,monkeypatch,holder,clock,False)
    kw['argv']+=['--v20-smoke']
    kw['feeds_factory']=lambda:{s:_FeedComLag(s,120) for s in runner.PAIRS}
    kw['monotonic']=lambda:clock['t']
    task=asyncio.ensure_future(fixes.dry._responder(holder,stop,clock))
    try:code=await runner.run(**kw)
    finally:stop['stop']=True;task.cancel()
    output=capsys.readouterr().out
    skips=[x for x in _le_cycle_log(tmp_path) if x.get('gate_reason')=='candle_close_unconfirmed']
    print(json.dumps({'exit':code,'skip_count':len(skips),'unique_targets':sorted(set(x['candle_close_alvo'] for x in skips)),'output':output}))
    assert len(skips)==1
    assert 'v20_smoke_done' in output
