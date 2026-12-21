import ast
from datetime import datetime,timezone
import inspect
import json
import sqlite3
import pytest
from engine.jobs import forex_demo_host as host
from engine.data.ff_calendar import FF_CALENDAR_URL
from test_forex_demo_host import fixture,NOW


@pytest.mark.asyncio
@pytest.mark.parametrize('kwargs',[
    {'forex_context_roles_enabled':1},
    {'forex_context_roles_enabled':True},
    {'forex_context_roles_enabled':True,'forex_context_role_provider':'bad'},
    {'forex_atlas_max_adjustment':True},
    {'forex_atlas_max_adjustment':float('nan')},
    {'forex_atlas_max_adjustment':float('inf')},
    {'forex_atlas_max_adjustment':-.001},
    {'forex_atlas_max_adjustment':.051},
])
async def test_host_roles_invalid_before_filesystem(tmp_path,kwargs):
    missing=tmp_path/'missing'
    with pytest.raises(ValueError):
        await host.run_forex_demo(missing,agents=[],packet_provider=lambda _:None,**kwargs)
    assert list(tmp_path.iterdir())==[]


async def run(root,**kwargs):
    agents,client,packet=fixture()
    result=await host.run_forex_demo(root,agents=agents,packet_provider=packet,
        clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,
        code_hash='a'*40,forex_payout_total_config='1.75',**kwargs)
    with sqlite3.connect(result['db_path']) as conn:
        rows=[(kind,json.loads(payload)) for kind,payload in conn.execute('SELECT kind,payload FROM journal')]
    return result,client,rows


@pytest.mark.asyncio
async def test_host_default_off_never_reads_injected_context(tmp_path):
    def bomb(_):raise AssertionError('provider read while OFF')
    report,client,rows=await run(tmp_path,forex_context_role_provider=bomb)
    assert len(client.calls)==18
    start=next(p for k,p in rows if k=='forex_demo_host_start')
    assert start['context_roles_enabled'] is False
    assert not report['execution_allowed']


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['blocked','clear','broken'])
async def test_host_reaches_roles_but_never_order_execution(tmp_path,monkeypatch,mode):
    calls=[]
    event=dict(title='CPI fixture',currency='USD',impact='High',forecast='2',previous='1',
        sourceURL=FF_CALENDAR_URL,source='forex_factory',epoch=NOW if mode=='blocked' else NOW-1801)
    async def provider(symbol):
        calls.append(symbol)
        if mode=='broken':raise RuntimeError('private detail not to log')
        return dict(events=[event],broker_market_open=True,max_age_s=120,
            usd_context={'available':True,'label':'PROXY','return':.01,'as_of_epoch':NOW,'previous_epoch':NOW-60})
    async def forbidden(*args,**kwargs):raise AssertionError('order reached')
    monkeypatch.setattr(host.DisabledOrders,'execute',forbidden)
    report,client,rows=await run(tmp_path,forex_context_roles_enabled=True,
        forex_context_role_provider=provider,forex_atlas_max_adjustment=.03)
    assert calls==list(host.MAJORS_PAIRS)
    holds=[p for k,p in rows if k=='forex_directional_hold']
    assert len(holds)==3 and all(p['execution_allowed'] is False for p in holds)
    assert len(client.calls)==(18 if mode=='clear' else 0)
    if mode!='clear':
        assert all(p['reason']==('tokei_blocked' if mode=='blocked' else 'context_roles_unavailable') for p in holds)
    else:
        readings=[p for k,p in rows if k=='forex_context_readings']
        assert len(readings)==3 and all(set(p['readings'])=={'entry_timer','analyst_context_score'} for p in readings)
    start=next(p for k,p in rows if k=='forex_demo_host_start')
    assert start['context_roles_enabled'] is True and start['atlas_max_adjustment']==.03
    assert report['execution_allowed'] is False
    assert 'private detail' not in json.dumps(rows)


def test_host_static_imports_unchanged_from_previous_audit():
    # stake_json: funcao pura (Decimal -> int/float), sem caminho de ordem; fonte unica do JSON do stake.
    expected={'pathlib','contextlib','sqlite3','engine.jobs.backup','engine.ops.durable_json','engine.orchestrator','engine.storage.db','engine.agents.forex_shadow_baselines','engine.jobs.forex_shadow_queue','engine.agents.forex_candle_shadow_settlement','json','os','inspect','decimal','engine.data.forex_proposal','engine.data.stake_json','engine.data.forex_universe_20261112'}  # constante pura dos 25 (issue 8)
    imports=set()
    for node in ast.walk(ast.parse(inspect.getsource(host))):
        if isinstance(node,ast.Import):imports.update(n.name for n in node.names)
        if isinstance(node,ast.ImportFrom):imports.add(node.module or '')
    assert imports==expected
