from decimal import Decimal
import copy,gzip,json,sqlite3
from datetime import datetime,timezone
from contextlib import closing
from pathlib import Path
import pytest
from engine.jobs.forex_demo_host import run_forex_demo,DisabledOrders,MAJORS_PAIRS as PAIRS,FOREX_HOST_APP_ID
from engine.ops.durable_json import OwnerLease,StatusOwnerBusy
from test_forex_run_cycle_gate import enabled

NOW=1700000000
def fixture():
    o,c,f=enabled()
    for a in o.agents:
        if hasattr(a,'memory_enabled'):a.memory_enabled=False
    def packet(symbol):
        p=copy.deepcopy(o.forex_cycle_input);p['candidate'].signal.symbol=symbol;p['trusted_scope']['symbol']=symbol
        p['eligible_symbols']=frozenset([symbol]);p['timing']=dict(next_entry_ms=NOW*1000+900000,candle_asof_ms=NOW*1000)
        return p
    return o.agents,c,packet
async def run(root,**kwargs):
    agents,c,p=fixture();result=await run_forex_demo(root,agents=agents,packet_provider=p,clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,**kwargs)
    return result,c

@pytest.mark.asyncio
async def test_isolated_db_roundtrip_backup_and_reopen(tmp_path):
    other=tmp_path/'shared.sqlite';sqlite3.connect(other).close();before=other.read_bytes()
    report,c=await run(tmp_path, code_hash='a'*40, forex_payout_total_config='1.75')
    assert len(c.calls)==18 and report['cycles_completed']==1 and not report['execution_allowed']
    db=report['db_path']
    with closing(sqlite3.connect(db)) as con:
        assert con.execute('PRAGMA application_id').fetchone()[0]==FOREX_HOST_APP_ID
        rows=[json.loads(x[0]) for x in con.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'")]
        assert len(rows)==3 and all(x['result']=='HOLD' and not x['execution_allowed'] for x in rows)
        start=json.loads(con.execute("SELECT payload FROM journal WHERE kind='forex_demo_host_start'").fetchone()[0])
        assert start['stake']==1 and start['currency']=='USD' and start['duration_s']==900
    restored=tmp_path/'restore.sqlite';restored.write_bytes(gzip.open(report['backup']['path']).read())
    with closing(sqlite3.connect(restored)) as con:
        assert con.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert con.execute("SELECT count(*) FROM journal WHERE kind='forex_directional_hold'").fetchone()[0]==3
    await run(tmp_path, code_hash='b'*40, forex_payout_total_config='1.75')
    with closing(sqlite3.connect(db)) as con:assert con.execute("SELECT count(*) FROM journal WHERE kind='forex_directional_hold'").fetchone()[0]==6
    assert other.read_bytes()==before

@pytest.mark.asyncio
@pytest.mark.parametrize('method',['buy','execute','authorize','proposal'])
async def test_orders_disabled(method):
    with pytest.raises(RuntimeError,match='orders_disabled'):await getattr(DisabledOrders().client,method)()

@pytest.mark.asyncio
async def test_lock_nonblocking_and_failure_releases(tmp_path):
    lease=OwnerLease(tmp_path/'forex_demo.sqlite').acquire()
    try:
        with pytest.raises(StatusOwnerBusy):await run(tmp_path, code_hash='c'*40, forex_payout_total_config='1.75')
        assert not (tmp_path/'forex_demo.sqlite').exists()
    finally:lease.release()
    agents,c,p=fixture()
    def broken(symbol):raise RuntimeError('provider failed')
    with pytest.raises(RuntimeError,match='provider failed'):
        await run_forex_demo(tmp_path,agents=agents,packet_provider=broken,code_hash='d'*40, forex_payout_total_config='1.75')
    assert list((tmp_path/'backups').glob('*.db.gz'))
    await run(tmp_path, code_hash='e'*40, forex_payout_total_config='1.75')

@pytest.mark.asyncio
async def test_foreign_db_unchanged(tmp_path):
    db=tmp_path/'forex_demo.sqlite'
    with closing(sqlite3.connect(db)) as c:c.execute('CREATE TABLE shared(a)');c.commit()
    before=db.read_bytes()
    with pytest.raises(ValueError,match='foreign'):await run(tmp_path, code_hash='a'*40, forex_payout_total_config='1.75')
    assert before==db.read_bytes() and not (tmp_path/'backups').exists()

@pytest.mark.asyncio
@pytest.mark.parametrize('target',['root','database','backup','lock','parent'])
async def test_symlink_refused(tmp_path,target):
    root=tmp_path/'root';root.mkdir();dest=tmp_path/'dest';dest.mkdir()
    if target=='root':root.rmdir();root.symlink_to(dest,target_is_directory=True)
    elif target=='parent':
        alias=tmp_path/'alias';alias.symlink_to(tmp_path,target_is_directory=True);root=alias/'root'
    else:(root/{'database':'forex_demo.sqlite','backup':'backups','lock':'.forex_demo.sqlite.owner'}[target]).symlink_to(dest)
    with pytest.raises(ValueError,match='symlink'):await run(root, code_hash='a'*40, forex_payout_total_config='1.75')

@pytest.mark.asyncio
@pytest.mark.parametrize('n',[True,0,21,None])
async def test_bad_cycles(tmp_path,n):
    with pytest.raises(ValueError,match='bounded'):await run(tmp_path,max_cycles=n,code_hash='a'*40, forex_payout_total_config='1.75')
    assert not (tmp_path/'forex_demo.sqlite').exists()

@pytest.mark.asyncio
async def test_real_scope_rejected_before_model(tmp_path):
    agents,c,p=fixture()
    def bad(s):
        packet=p(s);packet['trusted_scope']['environment']='real';return packet
    with pytest.raises(ValueError,match='demo pair'):await run_forex_demo(tmp_path,agents=agents,packet_provider=bad,code_hash='a'*40, forex_payout_total_config='1.75')
    assert not c.calls

@pytest.mark.asyncio
async def test_backup_failure_releases_lock(tmp_path,monkeypatch):
    import engine.jobs.forex_demo_host as m
    def fail(*args,**kwargs):raise OSError('backup failed')
    with monkeypatch.context() as patch:
        patch.setattr(m,'export_database_report',fail)
        with pytest.raises(OSError,match='backup failed'):await run(tmp_path, code_hash='a'*40, forex_payout_total_config='1.75')
    await run(tmp_path, code_hash='b'*40, forex_payout_total_config='1.75')

@pytest.mark.asyncio
async def test_missing_packet_hold_no_baseline(tmp_path):
    agents,c,p=fixture();report=await run_forex_demo(tmp_path,agents=agents,packet_provider=lambda s:None,code_hash='a'*40, forex_payout_total_config='1.75')
    assert not c.calls
    with closing(sqlite3.connect(report['db_path'])) as con:
        rows=[json.loads(x[0]) for x in con.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'")]
        assert len(rows)==3 and all(x['reason']=='input_missing' for x in rows)

@pytest.mark.asyncio
async def test_hardlinked_db_refused(tmp_path):
    import os
    other=tmp_path/'shared';other.write_bytes(b'unchanged');os.link(other,tmp_path/'forex_demo.sqlite')
    with pytest.raises(ValueError,match='hardlinked'):await run(tmp_path, code_hash='a'*40, forex_payout_total_config='1.75')
    assert other.read_bytes()==b'unchanged'

@pytest.mark.asyncio
async def test_wrong_pair_not_rewritten(tmp_path):
    agents,c,p=fixture()
    def bad(s):return p('frxGBPUSD')
    with pytest.raises(ValueError,match='demo pair'):await run_forex_demo(tmp_path,agents=agents,packet_provider=bad,code_hash='a'*40, forex_payout_total_config='1.75')
    assert not c.calls

def test_static_host_has_no_order_import_or_invocation():
    import ast,inspect
    import engine.jobs.forex_demo_host as host
    tree=ast.parse(inspect.getsource(host))
    forbidden={'buy','authorize','proposal','execute','send','send_request','request','connect_websocket'}
    imports=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):imports.extend(n.name for n in node.names)
        if isinstance(node,ast.ImportFrom):imports.append(node.module or '')
        if isinstance(node,ast.Call):
            name=node.func.attr if isinstance(node.func,ast.Attribute) else node.func.id if isinstance(node.func,ast.Name) else ''
            if name=='execute':
                assert isinstance(node.func,ast.Attribute) and isinstance(node.func.value,ast.Name)
                assert node.func.value.id in {'c','conn'}
                # Allow 1 arg for PRAGMA/SELECT, 2 args for parameterized journal queries
                assert len(node.args) in (1, 2)
                sql = node.args[0]
                # Normalize whitespace for comparison
                if isinstance(sql, ast.Constant):
                    normalized = ' '.join(sql.value.split())
                elif isinstance(sql, ast.JoinedStr):
                    # f-string like f'PRAGMA application_id={FOREX_HOST_APP_ID}'
                    parts = [p.value for p in sql.values if isinstance(p, ast.Constant)]
                    normalized = ''.join(parts)
                else:
                    assert False, f'Unexpected SQL node type: {type(sql)}'
                # Allow known single-arg queries
                if len(node.args) == 1:
                    assert normalized in ('PRAGMA application_id', 'PRAGMA application_id=', 'PRAGMA application_id=0x46444858', 'SELECT MAX(rowid) FROM journal')
                else:  # len == 2, parameterized query
                    assert normalized in ("SELECT rowid, payload FROM journal WHERE kind='forex_directional_hold' AND rowid > ? ORDER BY rowid")
            else:assert name not in forbidden
    # stake_json: funcao pura (Decimal -> int/float), sem caminho de ordem; fonte unica do JSON do stake.
    assert set(imports)=={'pathlib','contextlib','sqlite3','engine.jobs.backup','engine.ops.durable_json','engine.orchestrator','engine.storage.db','engine.agents.forex_shadow_baselines','engine.jobs.forex_shadow_queue','engine.agents.forex_candle_shadow_settlement','json','os','inspect','decimal','engine.data.forex_proposal','engine.data.stake_json','engine.data.forex_universe_20261112'}  # universo: constante pura dos 25 (issue 8)
    blocked=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='DisabledOrders')
    method=next(n for n in blocked.body if isinstance(n,ast.AsyncFunctionDef))
    assert len(method.body)==1 and isinstance(method.body[0],ast.Raise)
    assert host.DisabledOrders.buy is host.DisabledOrders.authorize is host.DisabledOrders.execute


# New minimal tests for shadow_baselines.jsonl

def _base_packet():
    """Use existing fixture provider as base, keep candidate+contexts."""
    _, _, p = fixture()
    return p

def _prices(symbol, entry_epoch):
    from decimal import Decimal
    return {
        'symbol': symbol,
        'entry_epoch': entry_epoch,
        'expiry_epoch': entry_epoch + 900,
        'entry_price': Decimal('1.10000'),
        'exit_price': Decimal('1.10010'),
        'provenance': 'verified_demo_prices',
    }

def _payouts(symbol, entry_epoch):
    from decimal import Decimal
    return {
        'symbol': symbol,
        'entry_epoch': entry_epoch,
        'expiry_epoch': entry_epoch + 900,
        'provenance': 'fixture-quote-1',
        'CALL': Decimal('1.85'),
        'PUT': Decimal('1.75'),
    }


@pytest.mark.asyncio
async def test_shadow_baselines_written_per_signal(tmp_path):
    """3 valid packets -> 3 JSONL lines (one per signal), not 6."""
    agents,c,p=fixture()
    def provider(symbol):
        base = p(symbol)  # use existing fixture provider with candidate+contexts
        base['trusted_scope']['signal_id'] = f'sig-{symbol}'
        base['shadow_baseline_evidence'] = {'prices': _prices(symbol, 1700000900), 'payouts': _payouts(symbol, 1700000900)}
        return base
    await run_forex_demo(tmp_path, agents=agents, packet_provider=provider, code_hash='a'*40, forex_payout_total_config='1.75')
    lines = (tmp_path/'shadow_baselines.jsonl').read_text().strip().split('\n')
    assert len(lines) == 3
    for i, line in enumerate(lines):
        rec = json.loads(line)
        assert rec['schema_version'] == 1
        assert rec['record_type'] == 'signal_observation'
        assert rec['signal_id'] == f'sig-{PAIRS[i]}'
        assert rec['commit_hash'] == 'a'*40
        assert rec['symbol'] == PAIRS[i]
        assert rec['candle_close_utc_epoch'] == 1700000000
        assert rec['entry_epoch'] == 1700000900
        assert rec['expiry_epoch'] == 1700001800
        assert rec['execution_allowed'] is False
        assert rec['hypothetical'] is True
        assert rec['currency'] == 'USD'
        assert rec['stake'] == '1'
        assert rec['duration_s'] == 900
        assert rec['environment'] == 'demo'
        assert rec['source_provenance'] == 'caller_supplied'
        assert rec['code_hash_verified'] is False
        assert len(rec['baselines']) == 2
        kinds = {b['identity'] for b in rec['baselines']}
        assert kinds == {'always_call', 'seeded_coin'}
        for b in rec['baselines']:
            assert b['seed'] == 19
            assert b['side'] in ('CALL', 'PUT')
            assert b['entry_price'] == '1.10000'
            assert b['exit_price'] == '1.10010'
            assert b['payout_total'] in ('1.85', '1.75')
            assert b['result'] in ('win', 'loss')
            assert b['profit'] in ('0.85', '0.75', '-1')
            assert 'price_ref' in b
            assert 'payout_ref' in b


@pytest.mark.asyncio
async def test_shadow_baselines_no_evidence_unavailable(tmp_path):
    """No shadow_baseline_evidence -> baselines have unavailable/null result, no fabricated prices."""
    agents,c,p=fixture()
    def provider(symbol):
        base = p(symbol)
        base['trusted_scope']['signal_id'] = f'sig-{symbol}'
        return base
    await run_forex_demo(tmp_path, agents=agents, packet_provider=provider, code_hash='b'*40, forex_payout_total_config='1.75')
    lines = (tmp_path/'shadow_baselines.jsonl').read_text().strip().split('\n')
    assert len(lines) == 3
    for line in lines:
        rec = json.loads(line)
        for b in rec['baselines']:
            assert b['entry_price'] is None
            assert b['exit_price'] is None
            assert b['payout_total'] is None
            assert b['profit'] is None
            assert b['result'] == 'unavailable'
            assert b['reason'] in ('prices_unavailable', 'payout_evidence_missing')
            assert b['price_ref'] is None
            assert b['payout_ref'] is None


@pytest.mark.asyncio
async def test_shadow_baselines_invalid_evidence_scope_fails(tmp_path):
    """Invalid evidence scope (wrong symbol/epoch) -> ValueError raised, not silently ignored."""
    agents,c,p=fixture()
    def provider(symbol):
        base = p(symbol)
        base['trusted_scope']['signal_id'] = f'sig-{symbol}'
        # Wrong symbol in prices
        base['shadow_baseline_evidence'] = {'prices': _prices('frxEURUSD', 1700000900), 'payouts': _payouts(symbol, 1700000900)}
        return base
    with pytest.raises(ValueError, match='prices symbol mismatch'):
        await run_forex_demo(tmp_path, agents=agents, packet_provider=provider, code_hash='c'*40, forex_payout_total_config='1.75')


@pytest.mark.asyncio
async def test_shadow_baselines_dedup_within_invocation(tmp_path):
    """Same signal_id+symbol+entry_epoch repeated in same invocation -> no duplicate records.
    Uses max_cycles=2 to truly test dedup across cycles within same invocation."""
    agents,c,p=fixture()
    def provider(symbol):
        base = p(symbol)
        base['trusted_scope']['signal_id'] = f'sig-{symbol}'
        base['shadow_baseline_evidence'] = {'prices': _prices(symbol, 1700000900), 'payouts': _payouts(symbol, 1700000900)}
        return base
    # Provide packets for all 3 pairs with max_cycles=2
    await run_forex_demo(tmp_path, agents=agents, packet_provider=provider, code_hash='d'*40, max_cycles=2, forex_payout_total_config='1.75')
    lines = (tmp_path/'shadow_baselines.jsonl').read_text().strip().split('\n')
    assert len(lines) == 3  # One per pair, not 6 or 9
    # Check signal_ids are unique per line
    sigs = [json.loads(l)['signal_id'] for l in lines]
    assert len(set(sigs)) == 3


# New integration tests for payout forwarding - parametrized for all config variants

@pytest.mark.asyncio
@pytest.mark.parametrize('payout_config,expected_calls,expected_filtered,expected_reason,expected_source,expected_estimate,expected_filter_active,expected_mode', [
    # (config_value, expected_llm_calls, expected_filtered_count, expected_hold_reason, expected_source, profit_estimate, real_filter_active, filter_mode)
    (None, 0, 3, 'PAYOUT_UNAVAILABLE', 'unavailable', False, False, 'unavailable'),
    ('1.75', 18, 0, None, 'config', True, False, 'configured'),  # string default
    (Decimal('1.75'), 18, 0, None, 'config', True, False, 'configured'),  # Decimal equal to threshold
    (Decimal('1.74'), 0, 3, 'PAYOUT_BELOW_MIN', 'config', True, False, 'configured'),  # below threshold
    (Decimal('1.80'), 18, 0, None, 'config', True, False, 'configured'),  # above threshold
])
async def test_host_payout_config_variants(tmp_path, payout_config, expected_calls, expected_filtered, expected_reason, expected_source, expected_estimate, expected_filter_active, expected_mode):
    """Parametrized test for all forex_payout_total_config variants."""
    from datetime import datetime, timezone
    agents, c, p = fixture()
    kwargs = dict(
        clock=lambda: datetime.fromtimestamp(NOW, timezone.utc),
        monotonic=lambda: 100.,
        code_hash='a'*40,
    )
    # Always pass the value, even None
    kwargs['forex_payout_total_config'] = payout_config

    report = await run_forex_demo(tmp_path, agents=agents, packet_provider=p, **kwargs)

    # LLM calls
    assert len(c.calls) == expected_calls
    # Return report
    assert report['filtered_signals_count'] == expected_filtered
    assert report['payout_source'] == expected_source
    assert report['payout_is_live'] is False
    assert report['profit_is_estimate'] == expected_estimate
    assert report['real_payout_filter_active'] == expected_filter_active
    assert report['filter_mode'] == expected_mode
    if payout_config is not None:
        assert report['configured_payout'] == str(payout_config)
    else:
        assert report['configured_payout'] is None

    # DB holds
    with closing(sqlite3.connect(report['db_path'])) as con:
        rows = [json.loads(x[0]) for x in con.execute(
            "SELECT payload FROM journal WHERE kind='forex_directional_hold'")]
        assert len(rows) == 3
        for r in rows:
            assert r['result'] == 'HOLD'
            if expected_reason:
                assert r['reason'] == expected_reason
            else:
                assert r['reason'] != 'PAYOUT_BELOW_MIN'
                assert r['reason'] != 'PAYOUT_UNAVAILABLE'

    # Host start journal
    with closing(sqlite3.connect(report['db_path'])) as con:
        start = json.loads(con.execute(
            "SELECT payload FROM journal WHERE kind='forex_demo_host_start'").fetchone()[0])
        assert start['payout_source'] == expected_source
        assert start['payout_is_live'] is False
        assert start['profit_is_estimate'] == expected_estimate
        assert start['real_payout_filter_active'] == expected_filter_active
        assert start['filter_mode'] == expected_mode
        if payout_config is not None:
            assert start['configured_payout'] == str(payout_config)
        else:
            assert start['configured_payout'] is None

    # JSONL
    lines = (tmp_path/'shadow_baselines.jsonl').read_text().strip().split('\n')
    assert len(lines) == 3
    for line in lines:
        rec = json.loads(line)
        assert rec['payout_is_live'] is False
        assert rec['payout_gate_reference_config'] == (str(payout_config) if payout_config is not None else None)
        assert rec['profit_is_estimate'] == expected_estimate
        assert rec['real_payout_filter_active'] == expected_filter_active
        assert rec['filter_mode'] == expected_mode
        for b in rec['baselines']:
            assert b['entry_price'] is None
            assert b['exit_price'] is None


@pytest.mark.asyncio
@pytest.mark.parametrize('bad_value', [True, False, float('nan'), float('inf'), Decimal('0.9')])
async def test_host_invalid_payout_config_raises_before_db(tmp_path, bad_value):
    """Invalid forex_payout_total_config -> ValueError before DB creation."""
    from datetime import datetime, timezone
    agents, c, p = fixture()
    with pytest.raises(ValueError):
        await run_forex_demo(
            tmp_path, agents=agents, packet_provider=p,
            clock=lambda: datetime.fromtimestamp(NOW, timezone.utc),
            monotonic=lambda: 100.,
            forex_payout_total_config=bad_value,
            code_hash='c'*40
        )
    # No DB created
    assert not (tmp_path/'forex_demo.sqlite').exists()

# ============================================================
# Integration test: one pair roundtrip with queue
# ============================================================

@pytest.mark.asyncio
async def test_host_queue_one_pair_roundtrip(tmp_path):
    """One pair EURUSD roundtrip: PREP opens pending (NO_QUORUM), entry captures, expiry settles with None config.
    Uses real enabled fixture wrappers, no fake journal, no monkeypatch.
    """
    from datetime import datetime, timezone
    agents, c, p = fixture()

    # Compute minute-aligned ENTRY epoch (required by queue)
    ENTRY = (1700000900000 // 60000) * 60000  # 1700000880000
    EXPIRY = ENTRY + 900000

    # Mutable clock: starts at ENTRY - 30000 (PREP, 30s before entry)
    clock_state = [ENTRY - 30000]
    def clock():
        return datetime.fromtimestamp(clock_state[0] / 1000, timezone.utc)

    def provider(symbol):
        if symbol != 'frxEURUSD':
            return None
        base = p(symbol)
        base['trusted_scope']['signal_id'] = 'roundtrip'
        base['trusted_scope']['decision_id'] = 'roundtrip'
        base['timing']['next_entry_ms'] = ENTRY
        base['timing']['candle_asof_ms'] = (clock_state[0] // 60000) * 60000
        # Candle evidence: empty at first (no entry candle yet)
        base['candle_shadow_evidence'] = {'candles': []}
        return base

    # First invocation: PREP phase (30s before entry), actually FINAL phase -> full analysis, NO_QUORUM
    report1 = await run_forex_demo(
        tmp_path, agents=agents, packet_provider=provider,
        clock=clock, monotonic=lambda: 100., max_cycles=1,
        code_hash='a'*40, forex_payout_total_config='1.75',
        candle_tie_policy='loss'
    )
    # Should have 1 pending (opened with NO_QUORUM)
    assert report1['shadow_pending_count'] == 1
    assert report1['shadow_completed_count'] == 0
    assert report1['tie_policy'] == 'loss'

    # Second invocation: at entry time + 2000ms, with entry candle
    clock_state[0] = ENTRY + 2000
    def provider2(symbol):
        if symbol != 'frxEURUSD':
            return None
        base = p(symbol)
        base['trusted_scope']['signal_id'] = 'roundtrip'
        base['trusted_scope']['decision_id'] = 'roundtrip'
        base['timing']['next_entry_ms'] = ENTRY
        base['timing']['candle_asof_ms'] = (clock_state[0] // 60000) * 60000
        # Entry candle: open at ENTRY//1000 - 60, close '1.10000'
        base['candle_shadow_evidence'] = {'candles': [
            {'symbol': 'frxEURUSD', 'epoch': ENTRY // 1000 - 60, 'close': '1.10000'}
        ]}
        return base

    report2 = await run_forex_demo(
        tmp_path, agents=agents, packet_provider=provider2,
        clock=clock, monotonic=lambda: 100., max_cycles=1,
        code_hash='b'*40, forex_payout_total_config='1.75',
        candle_tie_policy='loss'
    )
    # Still pending (expiry not reached), entry captured
    assert report2['shadow_pending_count'] == 1
    assert report2['shadow_completed_count'] == 0

    # Third invocation: at expiry + 2000ms, with expiry candle ONLY
    # Config is None -> should use stored old payout to settle
    clock_state[0] = EXPIRY + 2000
    def provider3(symbol):
        if symbol != 'frxEURUSD':
            return None
        base = p(symbol)
        base['trusted_scope']['signal_id'] = 'roundtrip'
        base['trusted_scope']['decision_id'] = 'roundtrip'
        base['timing']['next_entry_ms'] = ENTRY
        base['timing']['candle_asof_ms'] = (clock_state[0] // 60000) * 60000
        # Expiry candle only: open at EXPIRY//1000 - 60, close '1.10010'
        base['candle_shadow_evidence'] = {'candles': [
            {'symbol': 'frxEURUSD', 'epoch': EXPIRY // 1000 - 60, 'close': '1.10010'}
        ]}
        return base

    report3 = await run_forex_demo(
        tmp_path, agents=agents, packet_provider=provider3,
        clock=clock, monotonic=lambda: 100., max_cycles=1,
        code_hash='c'*40, forex_payout_total_config=None,  # None -> use stored payout
        candle_tie_policy='loss'
    )
    # Should settle: pending 0, completed 1
    assert report3['shadow_pending_count'] == 0
    assert report3['shadow_completed_count'] == 1
    assert report3['tie_policy'] == 'loss'

    # Read shadow_settlements.jsonl - should have 1 line
    lines = (tmp_path / 'shadow_settlements.jsonl').read_text().strip().split('\n')
    assert len(lines) == 1
    payload = json.loads(lines[0])
    # Check schema
    assert payload['schema_version'] == 1
    assert payload['record_type'] == 'candle_settlement'
    assert payload['signal_id'] == 'roundtrip'
    assert payload['pair'] == 'frxEURUSD'
    assert payload['entry_ms'] == ENTRY
    assert payload['entry_epoch'] == ENTRY // 1000
    assert payload['expiry_ms'] == EXPIRY
    assert payload['expiry_epoch'] == EXPIRY // 1000
    assert payload['mode'] == 'hypothetical'
    assert payload['source'] == 'closed_candle_proxy'
    assert payload['execution_allowed'] is False
    assert payload['hypothetical'] is True
    assert payload['duration_s'] == 900
    assert payload['stake'] == '1'
    assert payload['currency'] == 'USD'
    assert payload['environment'] == 'demo'
    assert payload['payout_source'] == 'config'
    assert payload['payout_is_live'] is False
    assert payload['profit_is_estimate'] is True
    assert payload['real_payout_filter_active'] is False
    assert payload['filter_mode'] == 'configured'
    assert payload['tie_policy'] == 'loss'
    assert 'event_id' in payload
    assert 'comparisons' in payload
    assert len(payload['comparisons']) == 3

    # Check all three comparisons have same entry/exit prices
    entry_prices = {c['entry_price'] for c in payload['comparisons']}
    exit_prices = {c['exit_price'] for c in payload['comparisons']}
    assert entry_prices == {'1.10000'}
    assert exit_prices == {'1.10010'}

    # Check TEAM result (should be unavailable NO_TRADE_QUORUM, side None)
    team = next(c for c in payload['comparisons'] if c['identity'] == 'team')
    assert team['result'] == 'unavailable'
    assert team['reason'] == 'NO_TRADE_QUORUM'
    assert team['side'] is None
    assert team['profit'] is None
    # Baselines should have win/loss based on their sides
    for c in payload['comparisons']:
        if c['identity'] in ('always_call', 'seeded_coin'):
            assert c['result'] in ('win', 'loss')
            assert c['profit'] in ('0.85', '0.75', '-1')

    # DB: pending 0, outbox delivered 1
    with closing(sqlite3.connect(report3['db_path'])) as con:
        pending_count = con.execute("SELECT count(*) FROM forex_shadow_pending").fetchone()[0]
        assert pending_count == 0
        outbox = con.execute("SELECT count(*) FROM forex_shadow_outbox WHERE delivered=1").fetchone()[0]
        assert outbox == 1


# ============================================================
# Step 2: skipped_pending audit test
# ============================================================

@pytest.mark.asyncio
async def test_host_skipped_pending_audit(tmp_path):
    """Second signal on same pair while first is pending -> skipped_pending status on second record.
    Uses max_cycles=2 to test within same invocation.
    """
    from datetime import datetime, timezone
    agents, c, p = fixture()

    # Compute minute-aligned ENTRY epoch (required by queue)
    ENTRY = (1700000900000 // 60000) * 60000  # 1700000880000

    # Mutable clock: starts at ENTRY - 30000 (30s before entry)
    clock_state = [ENTRY - 30000]
    def clock():
        return datetime.fromtimestamp(clock_state[0] / 1000, timezone.utc)

    call_count = [0]
    def provider(symbol):
        if symbol != 'frxEURUSD':
            return None
        call_count[0] += 1
        base = p(symbol)
        if call_count[0] == 1:
            # First signal: sig-1 at ENTRY
            base['trusted_scope']['signal_id'] = 'sig-1'
            base['trusted_scope']['decision_id'] = 'dec-1'
            base['timing']['next_entry_ms'] = ENTRY
            base['timing']['candle_asof_ms'] = (clock_state[0] // 60000) * 60000
            base['candle_shadow_evidence'] = {'candles': []}
        else:
            # Second signal: sig-2 at ENTRY+60000 (60s later), while first still pending
            base['trusted_scope']['signal_id'] = 'sig-2'
            base['trusted_scope']['decision_id'] = 'dec-2'
            base['timing']['next_entry_ms'] = ENTRY + 60000
            base['timing']['candle_asof_ms'] = (clock_state[0] // 60000) * 60000
            base['candle_shadow_evidence'] = {'candles': []}
        return base

    # Run with max_cycles=2 to process both signals in same invocation
    report = await run_forex_demo(
        tmp_path, agents=agents, packet_provider=provider,
        clock=clock, monotonic=lambda: 100., max_cycles=2,
        code_hash='a'*40, forex_payout_total_config='1.75',
        candle_tie_policy='loss'
    )

    # Should have 1 pending (first signal), 0 completed
    assert report['shadow_pending_count'] == 1
    assert report['shadow_completed_count'] == 0
    assert report['skipped_pending_count'] == 1
    assert report['tie_policy'] == 'loss'

    # Read shadow_baselines.jsonl - should have 2 lines
    lines = (tmp_path / 'shadow_baselines.jsonl').read_text().strip().split('\n')
    assert len(lines) == 2

    # First record: normal signal_observation
    rec1 = json.loads(lines[0])
    assert rec1['signal_id'] == 'sig-1'
    assert 'status' not in rec1  # No status field for normal record

    # Second record: skipped_pending
    rec2 = json.loads(lines[1])
    assert rec2['signal_id'] == 'sig-2'
    assert rec2['status'] == 'skipped_pending'
    assert rec2['reason'] == 'pair_has_pending'
    assert rec2['observed_utc_ms'] == clock_state[0]  # as_of_ms at that moment
    assert rec2['symbol'] == 'frxEURUSD'
    assert rec2['entry_utc_ms'] == ENTRY + 60000  # second signal's entry
    assert rec2['blocked_entry_ms'] == ENTRY
    assert rec2['blocked_signal_id'] == 'sig-1'
    # Baselines should still be present with unavailable fields
    assert len(rec2['baselines']) == 2
    for b in rec2['baselines']:
        assert b['entry_price'] is None
        assert b['exit_price'] is None
        assert b['result'] == 'unavailable'

    # Queue DB should still have only first pending
    with closing(sqlite3.connect(report['db_path'])) as con:
        pending = con.execute("SELECT signal_id, entry_ms FROM forex_shadow_pending").fetchall()
        assert len(pending) == 1
        assert pending[0][0] == 'sig-1'
        assert pending[0][1] == ENTRY


@pytest.mark.asyncio
async def test_host_skipped_pending_dedup_same_signal(tmp_path):
    """Same signal_id+entry repeated -> no extra skip count, no extra line.
    Uses max_cycles=3 to test dedup across cycles.
    """
    from datetime import datetime, timezone
    agents, c, p = fixture()

    ENTRY = (1700000900000 // 60000) * 60000  # 1700000880000

    clock_state = [ENTRY - 30000]
    def clock():
        return datetime.fromtimestamp(clock_state[0] / 1000, timezone.utc)

    call_count = [0]
    def provider(symbol):
        if symbol != 'frxEURUSD':
            return None
        call_count[0] += 1
        base = p(symbol)
        # Always same signal_id and entry
        base['trusted_scope']['signal_id'] = 'sig-same'
        base['trusted_scope']['decision_id'] = 'dec-same'
        base['timing']['next_entry_ms'] = ENTRY
        base['timing']['candle_asof_ms'] = (clock_state[0] // 60000) * 60000
        base['candle_shadow_evidence'] = {'candles': []}
        return base

    # Run with max_cycles=3 - same signal repeated
    report = await run_forex_demo(
        tmp_path, agents=agents, packet_provider=provider,
        clock=clock, monotonic=lambda: 100., max_cycles=3,
        code_hash='a'*40, forex_payout_total_config='1.75',
        candle_tie_policy='loss'
    )

    # Should have 1 pending, 0 completed, 0 skipped (dedup)
    assert report['shadow_pending_count'] == 1
    assert report['shadow_completed_count'] == 0
    assert report['skipped_pending_count'] == 0

    # Only 1 line in JSONL (dedup within invocation)
    lines = (tmp_path / 'shadow_baselines.jsonl').read_text().strip().split('\n')
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec['signal_id'] == 'sig-same'
    assert 'status' not in rec


# ============================================================
# Step 3: JSONL cap test
# ============================================================

@pytest.mark.asyncio
@pytest.mark.asyncio
@pytest.mark.parametrize('filekind', ['baseline', 'settlement'])
async def test_host_jsonl_limit_pauses_shadow_and_preserves(tmp_path, filekind):
    """Test that ShadowJsonlLimit pauses shadow writes (not stop host), preserves DB/backup, no file mutation.
    Host continues all cycles, shadow_paused=True, warning logged once (global max 1 per run)."""
    from decimal import Decimal
    from datetime import datetime, timezone
    agents, c, p = fixture()

    if filekind == 'baseline':
        # Baseline cap: run host with max_bytes=1, should pause on first write
        # Pre-seed file with 1 byte 'X' to ensure existing bytes unchanged on failure
        baseline_file = tmp_path / 'shadow_baselines.jsonl'
        baseline_file.write_bytes(b'X')

        collected_symbols = []
        def provider(symbol):
            collected_symbols.append(symbol)
            base = p(symbol)
            base['trusted_scope']['signal_id'] = f'sig-{symbol}'
            base['shadow_baseline_evidence'] = {
                'prices': {'symbol': symbol, 'entry_epoch': 1700000900, 'expiry_epoch': 1700001800,
                          'entry_price': Decimal('1.10000'), 'exit_price': Decimal('1.10010'),
                          'provenance': 'verified_demo_prices'},
                'payouts': {'symbol': symbol, 'entry_epoch': 1700000900, 'expiry_epoch': 1700001800,
                           'provenance': 'fixture-quote-1', 'CALL': Decimal('1.85'), 'PUT': Decimal('1.75')}
            }
            return base

        # max_cycles=4: 1 overflow cycle + 3 full cycles after pause
        report = await run_forex_demo(
            tmp_path, agents=agents, packet_provider=provider,
            clock=lambda: datetime.fromtimestamp(1700000000, timezone.utc),
            monotonic=lambda: 100.,
            code_hash='a'*40, forex_payout_total_config='1.75',
            candle_tie_policy='loss',
            shadow_jsonl_max_bytes=1,  # cap at 1 byte
            max_cycles=4
        )

        # Host completed all cycles
        assert report['cycles_completed'] == 4
        assert report['execution_allowed'] is False
        # Shadow writes paused
        assert report['shadow_paused'] is True
        assert report['shadow_pause_reason'] in ('baseline_cap', 'startup_cap', 'advance_cap', 'export_cap')
        # Default cap returned
        assert report['shadow_jsonl_max_bytes'] == 1

        # Verify file unchanged (still 'X')
        assert baseline_file.read_bytes() == b'X'

        # Verify DB has warning journal entry - EXACTLY ONE (global max)
        with closing(sqlite3.connect(tmp_path / 'forex_demo.sqlite')) as con:
            rows = [json.loads(x[0]) for x in con.execute(
                "SELECT payload FROM journal WHERE kind='forex_shadow_jsonl_limit'")]
            assert len(rows) == 1, f"Expected 1 warning, got {len(rows)}"
            assert rows[0]['reason'] == 'shadow_jsonl_limit_reached'
            assert 'shadow_baselines.jsonl' in rows[0]['file']
            assert rows[0]['max_bytes'] == 1
            assert rows[0]['writes_stopped'] is True
            assert rows[0]['execution_allowed'] is False
            # Verify cycle_index is present
            assert 'cycle_index' in rows[0]

        # Verify all provider calls happened: 4 cycles * 3 pairs = 12
        assert collected_symbols == list(PAIRS) * 4

        # Verify backup was created and lock released
        assert list(tmp_path.glob('backups/*.db.gz'))

    else:  # settlement
        # Settlement cap: use REAL API to create DB with pending/outbox, then hit cap on startup export
        from engine.jobs.forex_shadow_queue import ForexShadowQueue

        ENTRY = (1700000900000 // 60000) * 60000  # 1700000880000
        EXPIRY = ENTRY + 900000

        # Step 1: Run host with provider=None to create owned DB with correct schema
        def provider_none(symbol):
            return None

        report1 = await run_forex_demo(
            tmp_path, agents=agents, packet_provider=provider_none,
            clock=lambda: datetime.fromtimestamp(1700000000, timezone.utc),
            monotonic=lambda: 100.,
            code_hash='b'*40, forex_payout_total_config='1.75',
            candle_tie_policy='loss'
            # default shadow_jsonl_max_bytes=10MiB
        )

        # Step 2: Open DB, use ForexShadowQueue API to enqueue + advance to create undelivered outbox
        db_path = report1['db_path']
        with closing(sqlite3.connect(db_path)) as con:
            queue = ForexShadowQueue(con)
            # Enqueue a pending entry
            queue.enqueue(
                signal_id='bootstrap',
                pair='frxEURUSD',
                entry_ms=ENTRY,
                team_side=None,
                team_reason='NO_TRADE_QUORUM',
                payout_total_config=Decimal('1.75'),
                tie_policy='loss',
                code_hash=None,
                open_asof_ms=ENTRY - 30000
            )
            # Advance with entry + expiry candles to create outbox
            queue.advance('frxEURUSD', EXPIRY + 2000, [
                {'symbol': 'frxEURUSD', 'epoch': ENTRY // 1000 - 60, 'close': '1.10000'},
                {'symbol': 'frxEURUSD', 'epoch': EXPIRY // 1000 - 60, 'close': '1.10010'},
            ])
            con.commit()

        # Verify outbox has undelivered event
        with closing(sqlite3.connect(db_path)) as con:
            outbox_count = con.execute("SELECT count(*) FROM forex_shadow_outbox WHERE delivered=0").fetchone()[0]
            assert outbox_count == 1

        # Step 3: Run host with cap=1 on settlement file - should hit cap on startup export
        # Target file MUST BE ABSENT before cap call (no pre-seed!)
        settlements_file = tmp_path / 'shadow_settlements.jsonl'
        assert not settlements_file.exists()

        collected_symbols = []
        def provider_none2(symbol):
            collected_symbols.append(symbol)
            return None

        # max_cycles=3: 3 full cycles after pause
        report2 = await run_forex_demo(
            tmp_path, agents=agents, packet_provider=provider_none2,
            clock=lambda: datetime.fromtimestamp(1700000000, timezone.utc),
            monotonic=lambda: 100.,
            code_hash='c'*40, forex_payout_total_config='1.75',
            candle_tie_policy='loss',
            shadow_jsonl_max_bytes=1,  # cap at 1 byte
            max_cycles=3
        )

        # Host completed all cycles
        assert report2['cycles_completed'] == 3
        assert report2['execution_allowed'] is False
        # Shadow writes paused
        assert report2['shadow_paused'] is True
        assert report2['shadow_pause_reason'] == 'startup_cap'
        # Default cap returned
        assert report2['shadow_jsonl_max_bytes'] == 1

        # Verify settlement file was not created (append blocked before write)
        assert not settlements_file.exists()

        # Verify outbox still has undelivered event (not acked)
        with closing(sqlite3.connect(db_path)) as con:
            outbox_count = con.execute("SELECT count(*) FROM forex_shadow_outbox WHERE delivered=0").fetchone()[0]
            assert outbox_count == 1  # still there, not acked

            # Verify warning journal - EXACTLY ONE (global max)
            rows = [json.loads(x[0]) for x in con.execute("SELECT payload FROM journal WHERE kind='forex_shadow_jsonl_limit'")]
            assert len(rows) == 1, f"Expected 1 warning, got {len(rows)}"
            assert rows[0]['reason'] == 'shadow_jsonl_limit_reached'
            assert 'shadow_settlements.jsonl' in rows[0]['file']
            assert rows[0]['max_bytes'] == 1
            assert rows[0]['writes_stopped'] is True
            assert rows[0]['execution_allowed'] is False
            assert 'cycle_index' in rows[0]

        # Verify all provider calls happened: 3 cycles * 3 pairs = 9
        assert collected_symbols == list(PAIRS) * 3

        # Verify backup was created and lock released
        assert list(tmp_path.glob('backups/*.db.gz'))

# Exact byte boundary test using _append_shadow_jsonl helper directly
@pytest.mark.parametrize('over_by', [0, 1])
def test_host_jsonl_exact_byte_boundary(tmp_path, over_by):
    """Test exact byte boundary: cap=current+batch-over_by. over_by=0 accepts, over_by=1 rejects."""
    from engine.jobs.forex_demo_host import _append_shadow_jsonl, ShadowJsonlLimit
    import json

    path = tmp_path / 'bytes.jsonl'
    before = b'{}\n'
    path.write_bytes(before)
    records = [{'label': 'ação'}]
    batch = (json.dumps(records[0], allow_nan=False) + '\n').encode('utf-8')
    cap = len(before) + len(batch) - over_by
    if over_by:
        with pytest.raises(ShadowJsonlLimit):
            _append_shadow_jsonl(path, records, cap)
        assert path.read_bytes() == before
    else:
        _append_shadow_jsonl(path, records, cap)
        assert path.read_bytes() == before + batch


# Test default cap is 10MiB and returned in report
@pytest.mark.asyncio
async def test_host_default_cap_returned(tmp_path):
    """Default shadow_jsonl_max_bytes=10MiB should be in start journal and return report."""
    agents, c, p = fixture()

    def provider(symbol):
        base = p(symbol)
        base['trusted_scope']['signal_id'] = f'sig-{symbol}'
        return base

    report = await run_forex_demo(
        tmp_path, agents=agents, packet_provider=provider,
        clock=lambda: datetime.fromtimestamp(1700000000, timezone.utc),
        monotonic=lambda: 100.,
        code_hash='a'*40, forex_payout_total_config='1.75',
        # shadow_jsonl_max_bytes omitted -> default 10MiB
    )

    assert report['shadow_jsonl_max_bytes'] == 10 * 1024 * 1024

    with closing(sqlite3.connect(report['db_path'])) as con:
        start = json.loads(con.execute(
            "SELECT payload FROM journal WHERE kind='forex_demo_host_start'").fetchone()[0])
        assert start['shadow_jsonl_max_bytes'] == 10 * 1024 * 1024


def test_host_subprocess_restart_rollback_to_pending(tmp_path):
    """SIGKILL inside advance rolls back; fresh runners settle exactly once."""
    import os
    import signal
    import subprocess
    import sys
    import time

    entry = 1700000880000
    expiry = entry + 900000
    db = tmp_path / 'forex_demo.sqlite'
    ready = tmp_path / 'transaction-ready'
    repo = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join([str(repo), str(repo / 'tests'), env.get('PYTHONPATH', '')])
    child = r'''
import asyncio,json,sys,time
from pathlib import Path
from datetime import datetime,timezone
from test_forex_demo_host import fixture
from engine.jobs.forex_demo_host import run_forex_demo,DisabledOrders
from engine.jobs.forex_shadow_queue import ForexShadowQueue
root=Path(sys.argv[1]);phase=sys.argv[2];entry=1700000880000;expiry=entry+900000
now={'pending':entry-30000,'entry':entry+2000,'kill':expiry+2000,'settle':expiry+2000,'replay':expiry+5000}[phase]
if phase=='kill':
    original=ForexShadowQueue._update_watermark
    def blocked(self,pair,entry_ms):
        original(self,pair,entry_ms)
        assert self.conn.in_transaction
        assert self.conn.execute('SELECT count(*) FROM forex_shadow_pending').fetchone()[0]==0
        assert self.conn.execute('SELECT count(*) FROM forex_shadow_outbox').fetchone()[0]==0
        (root/'transaction-ready').write_text('deleted-but-uncommitted')
        while True:time.sleep(.05)
    ForexShadowQueue._update_watermark=blocked
async def forbidden(*a,**k):raise AssertionError('order attempted')
for name in ('buy','proposal','authorize','execute'):setattr(DisabledOrders,name,forbidden)
agents,client,packet=fixture()
def provider(symbol):
    if symbol!='frxEURUSD':return None
    p=packet(symbol)
    p['trusted_scope']['signal_id']='restart-atomic'
    p['trusted_scope']['decision_id']='restart-atomic'
    p['timing']={'next_entry_ms':entry,'candle_asof_ms':(now//60000)*60000}
    candles=[] if phase=='pending' else [{'symbol':symbol,'epoch':(entry if phase=='entry' else expiry)//1000-60,'close':'1.10000' if phase=='entry' else '1.10010'}]
    p['candle_shadow_evidence']={'candles':candles}
    return p
report=asyncio.run(run_forex_demo(root,agents=agents,packet_provider=provider,max_cycles=1,
 clock=lambda:datetime.fromtimestamp(now/1000,timezone.utc),monotonic=lambda:100.,
 code_hash=('a' if phase=='pending' else 'b')*40,
 forex_payout_total_config='1.75' if phase=='pending' else None,candle_tie_policy='loss'))
print(json.dumps(report,default=str))
'''

    def command(phase):
        return [sys.executable, '-c', child, str(tmp_path), phase]

    def run_phase(phase):
        result = subprocess.run(command(phase), cwd=repo, env=env, capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout.splitlines()[-1])

    first = run_phase('pending')
    assert first['shadow_pending_count'] == 1
    assert first['shadow_resumed_pending_count'] == 0
    captured = run_phase('entry')
    assert captured['shadow_resumed_pending_count'] == 1
    with closing(sqlite3.connect(db)) as con:
        before = con.execute('SELECT status,entry_price_str,code_hash,payout_total_config FROM forex_shadow_pending').fetchone()
        assert before == ('pending', '1.10000', 'a' * 40, '1.75')
    proc = subprocess.Popen(command('kill'), cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 15
        while not ready.exists():
            assert proc.poll() is None, proc.communicate(timeout=1)
            assert time.monotonic() < deadline, 'transaction marker timeout'
            time.sleep(.02)
        with closing(sqlite3.connect(db)) as con:
            assert con.execute('SELECT count(*) FROM forex_shadow_pending').fetchone()[0] == 1
            assert con.execute('SELECT count(*) FROM forex_shadow_outbox').fetchone()[0] == 0
        proc.kill()
        assert proc.wait(timeout=5) == -signal.SIGKILL
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.communicate(timeout=5)
    with closing(sqlite3.connect(db)) as con:
        assert con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert con.execute('SELECT status,entry_price_str,code_hash,payout_total_config FROM forex_shadow_pending').fetchone() == before
        assert con.execute('SELECT count(*) FROM forex_shadow_outbox').fetchone()[0] == 0
        assert con.execute('SELECT count(*) FROM forex_shadow_watermark').fetchone()[0] == 0
    with OwnerLease(db):
        pass
    settled = run_phase('settle')
    assert settled['shadow_resumed_pending_count'] == 1
    assert settled['shadow_pending_count'] == 0
    assert settled['shadow_completed_count'] == 1
    path = tmp_path / 'shadow_settlements.jsonl'
    original = path.read_bytes()
    lines = original.splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload['code_hash'] == 'a' * 40
    assert (payload['entry_ms'], payload['expiry_ms']) == (entry, expiry)
    assert payload['tie_policy'] == 'loss'
    for comparison in payload['comparisons']:
        assert comparison['entry_price'] == '1.10000'
        assert comparison['exit_price'] == '1.10010'
        assert Decimal(comparison['payout_total']) == Decimal('1.75')
        if comparison['identity'] == 'team':
            assert comparison['result'] == 'unavailable'
            assert comparison['reason'] == 'NO_TRADE_QUORUM'
            assert comparison['profit'] is None
        else:
            win = comparison['side'] == 'CALL'
            assert comparison['result'] == ('win' if win else 'loss')
            assert Decimal(comparison['profit']) == (Decimal('.75') if win else Decimal('-1'))
    replayed = run_phase('replay')
    assert replayed['shadow_resumed_pending_count'] == 0
    assert replayed['shadow_completed_count'] == 0
    assert path.read_bytes() == original
    with closing(sqlite3.connect(db)) as con:
        assert con.execute('SELECT count(*) FROM forex_shadow_pending').fetchone()[0] == 0
        assert con.execute('SELECT event_id,delivered FROM forex_shadow_outbox').fetchall() == [(payload['event_id'], 1)]
        starts = [json.loads(row[0]) for row in con.execute("SELECT payload FROM journal WHERE kind='forex_demo_host_start' ORDER BY rowid")]
        assert [row['shadow_resumed_pending_count'] for row in starts] == [0, 1, 1, 1, 0]


# Host/adapter boundary fixtures only, never evidence of actual network quorum.
from types import SimpleNamespace
from engine.data.forex_proposal import DerivForexProposal, REQUIRED_ENDPOINT
from engine.orchestrator import Orchestrator


def proposal_fixture(payout='1.72'):
    requests=[]
    async def transport(req):
        requests.append(dict(req))
        return dict(msg_type='proposal',req_id=req['req_id'],echo_req=dict(req),
            proposal=dict(id='fixture-only',ask_price='1.0',payout=payout if req['contract_type']=='CALL' else '1.82'))
    snapshot=dict(account_id='DOTFAKE01',account_type='demo',currency='USD',status='active',endpoint=REQUIRED_ENDPOINT,generation=1)
    return DerivForexProposal(transport,lambda:dict(snapshot),clock=lambda:100.,stake_usd=Decimal('1'),account_id='DOTFAKE01'),requests


@pytest.mark.asyncio
async def test_host_adapter_no_quorum_does_not_claim_observed_quote(tmp_path):
    adapter,requests=proposal_fixture()
    report,client=await run(tmp_path,forex_proposal_adapter=adapter,forex_stake_usd=Decimal('1'),forex_payout_total_config=None)
    assert len(client.calls)==18 and requests==[]
    assert report['real_payout_filter_active'] is True and report['filter_mode']=='proposal'
    assert report['payout_is_live'] is False and report['live_quotes_observed']==0
    assert report['first_live_payout'] is None and report['shadow_pending_count']==0
    assert not (tmp_path/'shadow_baselines.jsonl').exists()


@pytest.mark.asyncio
@pytest.mark.parametrize('payout,expected',[('1.72','PAYOUT_BELOW_MIN'),('1.75','CALL')])
async def test_host_adapter_tracks_only_observed_sanitized_quotes(tmp_path,monkeypatch,payout,expected):
    adapter,requests=proposal_fixture(payout)
    async def collect(self,*args,**kwargs):return {'envelope':SimpleNamespace(agents=[])}
    def select(self,*args,**kwargs):return SimpleNamespace(result='CALL')
    monkeypatch.setattr(Orchestrator,'collect_forex_votes',collect)
    monkeypatch.setattr(Orchestrator,'select_forex_votes',select)
    agents,client,provider=fixture()
    def packet(symbol):
        value=provider(symbol)
        value['timing']['next_entry_ms']=NOW*1000+30000
        value['candle_shadow_evidence']={'candles':[]}
        return value
    report=await run_forex_demo(tmp_path,agents=agents,packet_provider=packet,
        clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,
        forex_proposal_adapter=adapter,forex_stake_usd=Decimal('1'),forex_payout_total_config='100')
    assert len(requests)==6 and report['live_quotes_observed']==3 and report['payout_is_live'] is True
    first=report['first_live_payout']
    assert first['symbol']=='frxEURUSD' and first['selected_side']=='CALL'
    assert first['raw_payout']==payout and first['ask_price']=='1.0'
    assert Decimal(first['payout_total'])==Decimal(payout) and first['reason']==expected
    assert first['opposite_payout']=='1.82' and 'fixture-only' not in json.dumps(first)
    assert report['shadow_pending_count']==0 and not (tmp_path/'shadow_baselines.jsonl').exists()
    with closing(sqlite3.connect(report['db_path'])) as conn:
        start=json.loads(conn.execute("SELECT payload FROM journal WHERE kind='forex_demo_host_start'").fetchone()[0])
        holds=[json.loads(row[0]) for row in conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'")]
    assert start['payout_is_live'] is False and all(not row['execution_allowed'] for row in holds)
    assert all(row['reason']==expected for row in holds)


@pytest.mark.asyncio
async def test_host_invalid_adapter_rejected_before_files(tmp_path):
    agents,client,provider=fixture()
    with pytest.raises(ValueError,match='DerivForexProposal'):
        await run_forex_demo(tmp_path,agents=agents,packet_provider=provider,forex_proposal_adapter=object())
    assert list(tmp_path.iterdir())==[] and not client.calls
