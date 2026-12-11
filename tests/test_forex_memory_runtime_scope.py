"""Forex vs synthetic_index asset class isolation in verified memory scope.

Tests that _verified_scope, _evidence, and _contract_evidence correctly
derive and enforce asset_class from symbol (frx prefix = forex, otherwise
synthetic_index). Real persisted proof join, not helper-only.
"""
import json
import sqlite3

import pytest

from engine.agents.memory import AgentMemoryStore
from engine.agents.memory_ledger import MemoryLedger
from engine.agents.memory_runtime import (mark_verified_journal_outcomes,
                                          verified_settleable_ids,
                                          link_verified_outcomes_to_ledger, _verified_scope)
from engine.models import Vote
from engine.ops.demo_guard import demo_account_ref

# Reuse fixtures and constants from test_memory_p0_isolation
TEST_KEY = b'p0-test-local-key-32bytes-padded!'
EVAL_SCOPE = dict(broker='deriv', asset_class='synthetic_index', product='options',
                  contract_family='rise_fall', symbol='R_100', environment='demo',
                  duration_s=60)
DECIDED = 1_700_000_000


def _decision(store, signal_id, scope, *, ts=DECIDED):
    """scope is a dict"""
    store.store_decision(signal_id=signal_id, symbol=scope['symbol'], direction='CALL',
                         regime='trend', vote=Vote('favor', True, 0.8, 'test'),
                         scope=json.dumps(scope, sort_keys=True), decided_ts=ts)


def _proof(store, signal_id, contract_id, *, won=True, duration=60, symbol='R_100'):
    """Evidência persistida de contrato DEMO confirmado (decisions/orders/
    signals/journal consistentes), como faz o caminho real de settlement."""
    eval_scope = dict(EVAL_SCOPE, symbol=symbol, duration_s=duration)
    store.conn.execute('INSERT INTO signals VALUES(?,?)', (int(signal_id), symbol))
    store.conn.execute('INSERT INTO decisions VALUES(?,?)', (int(signal_id) + 1000, int(signal_id)))
    store.conn.execute('INSERT INTO orders VALUES(?,?,?,?)',
                       (int(signal_id) + 1000, contract_id, 'won' if won else 'lost', duration))
    result = dict(contract_id=contract_id, won=won, epoch_close=DECIDED + duration,
                  evaluation_scope=eval_scope,
                  source_adapter_origin='deriv_demo_broker',
                  account_ref=demo_account_ref('VRTC9999', TEST_KEY))
    store.conn.execute('INSERT INTO journal VALUES(?,?,?,?)',
                       (int(signal_id), (DECIDED + duration + 10) * 1000, 'result',
                        json.dumps(result)))
    store.conn.commit()


@pytest.fixture
def store(tmp_path):
    s = AgentMemoryStore(sqlite3.connect(tmp_path / "mem.sqlite"), clock=lambda: 1_700_000_400)
    s.conn.executescript(
        'CREATE TABLE decisions(id INTEGER, signal_id INTEGER);'
        'CREATE TABLE orders(decision_id INTEGER, contract_id INTEGER, status TEXT, duration_s INTEGER);'
        'CREATE TABLE signals(id INTEGER, symbol TEXT);'
        "CREATE TABLE engine_state(key TEXT PRIMARY KEY, value TEXT);INSERT INTO engine_state VALUES('cut_epoch_signal_id','0');"
        'CREATE TABLE journal(id INTEGER, ts INTEGER, kind TEXT, payload TEXT);')
    return s


@pytest.mark.parametrize("symbol,asset_class,accepted", [
    ("R_100", "synthetic_index", True),
    ("frxEURUSD", "forex", True),
    ("R_100", "forex", False),
    ("frxEURUSD", "synthetic_index", False),
])
def test_verified_scope_asset_class_isolation(store, symbol, asset_class, accepted):
    """Verified scope accepts matching symbol/asset_class, rejects mismatched."""
    # Build scope from EVAL_SCOPE with actual symbol and tested class + provenance
    scope = dict(EVAL_SCOPE, symbol=symbol, asset_class=asset_class,
                 provenance_class='confirmed_demo_contract')

    assert _verified_scope(scope) is accepted

    # Store decision with this scope
    _decision(store, '1', scope)

    # Create proof with the same symbol
    _proof(store, '1', 777, symbol=symbol)

    # Edit journal result evaluation_scope to scope WITHOUT provenance, commit
    eval_scope_no_prov = dict(scope)
    eval_scope_no_prov.pop('provenance_class', None)
    store.conn.execute(
        "UPDATE journal SET payload = json_set(payload, '$.evaluation_scope', json(?)) WHERE id = 1",
        (json.dumps(eval_scope_no_prov),))
    store.conn.commit()

    # MemoryLedger sameconn clock 1700000500; capture_decision op1 same scope
    ledger = MemoryLedger(store.conn, clock=lambda: 1_700_000_500)
    ledger.capture_decision(operation_id='1', scope=scope, snapshot={'direction': 'CALL'},
                            votes=[], decided_ts=DECIDED)

    # Assert mark_verified_journal_outcomes result ['1'] for accepted else []
    marked = mark_verified_journal_outcomes(store, limit=1)
    assert marked == (['1'] if accepted else [])

    # verified_settleable_ids same
    settleable = verified_settleable_ids(store, limit=1)
    assert settleable == (['1'] if accepted else [])

    # link_verified_outcomes_to_ledger same
    linked = link_verified_outcomes_to_ledger(store, ledger, limit=1)
    assert linked == (['1'] if accepted else [])

    # rerun link[] always
    linked2 = link_verified_outcomes_to_ledger(store, ledger, limit=1)
    assert linked2 == []




def test_contrato_noturno_datas_pareamento_troca_e_ausencia():
    from engine.agents.memory_runtime import build_nightly_contract

    start, end, cutoff = 1796774400, 1796860800, 1796864400
    active = dict(id='cerebro-atual', treinado_desde=start, treinado_ate=end,
                  dados_ate=cutoff, hash='interno', versao_anterior='interna')
    arms = dict(nova=dict(versao='cerebro-nova', acuracia=0.40, n=20,
                          retorno_liquido_por_stake=0.2),
                atual=dict(versao='cerebro-atual', acuracia=0.60, n=20,
                           retorno_liquido_por_stake=-0.1))
    proof = dict(data=cutoff, status='melhor', cobertura=0.5, estabilidade=0.13, **arms)
    no_data = build_nightly_contract(environment='demo')
    assert no_data == {'cerebro_troca': {'status': 'sem_dados'}, 'licoes': []}
    no_switch = build_nightly_contract(environment='demo', active=active, proof=proof,
                                      switch={'status': 'sem_troca'})
    assert no_switch['cerebro_troca'] == {'status': 'sem_troca'}
    assert no_switch['cerebro_versao'] == dict(id='cerebro-atual', treinado_desde=start,
                                              treinado_ate=end, dados_ate=cutoff)
    assert no_switch['cerebro_prova'] == proof
    history = dict(versao='cerebro-atual', data=cutoff)
    for status in ('trocou', 'sem_troca', 'rollback', 'sem_dados'):
        switch = dict(status=status, ultima_troca=history)
        out = build_nightly_contract(environment='demo', switch=switch)
        assert out['cerebro_troca'] == switch
    insufficient = dict(data=cutoff, status='amostra_insuficiente', cobertura=0,
                        estabilidade=None, **{key: dict(versao=arm['versao'],
                            acuracia=None, n=0, retorno_liquido_por_stake=None)
                            for key, arm in arms.items()})
    assert build_nightly_contract(environment='demo', proof=insufficient)[
        'cerebro_prova'] == insufficient
    with pytest.raises(ValueError, match='proof_return_status'):
        build_nightly_contract(environment='demo', proof=dict(proof, status='pior'))
    with pytest.raises(ValueError, match='paired_cases'):
        build_nightly_contract(environment='demo', proof=dict(proof, atual=dict(arms['atual'], n=19)))
    with pytest.raises(ValueError, match='training_period'):
        build_nightly_contract(environment='demo', active=dict(active, treinado_desde=end+1))
    with pytest.raises(ValueError, match='utc_epoch'):
        build_nightly_contract(environment='demo', active=dict(active, treinado_desde=True))
    with pytest.raises(ValueError, match='without_history'):
        build_nightly_contract(environment='demo', switch={'status': 'trocou'})
    with pytest.raises(ValueError, match='demo_only'):
        build_nightly_contract(environment='real')


def test_contrato_noturno_licoes_criacao_utc_ordenacao_limite_e_privacidade():
    from contextlib import closing
    from datetime import date, timedelta

    from engine.agents.memory_runtime import build_nightly_contract
    from engine.data.agent_learning import texto_reflexao_demonstrada

    text = texto_reflexao_demonstrada(dict(result='win', direction='CALL',
                                          agent_kind='control'))
    stamp = [1796950000]
    with closing(sqlite3.connect(':memory:')) as conn:
        ledger = MemoryLedger(conn, clock=lambda: stamp[0])
        original = stamp[0]
        for i in range(25):
            day = (date(2026, 11, 1) + timedelta(days=i)).isoformat()
            ledger.record_nightly_lesson(trade_id='op:77', agent='favor', lesson_date=day,
                                        text=text, environment='demo')
            stamp[0] += 1
        ledger.record_nightly_lesson(trade_id='op:77', agent='favor', lesson_date='2026-11-25',
                                    text=text, environment='demo')  # replay não atualiza criação
        ledger.record_nightly_lesson(trade_id='op:77', agent='favor', lesson_date='2026-11-26',
                                    text='texto não permitido de origem externa', environment='demo')
        ledger.record_nightly_lesson(trade_id='op:80', agent='favor', lesson_date='2026-11-26',
                                    text=text, environment='demo')
        conn.execute('UPDATE nightly_lessons SET created_ts=NULL WHERE trade_id=? AND lesson_date=?',
                     ('op:77', '2026-11-24'))
        rows = build_nightly_contract(environment='demo', ledger=ledger, trade_id='op:77')['licoes']
        assert len(rows) == 20
        assert [r['data'] for r in rows] == [original + i for i in (24, *range(22, 3, -1))]
        assert all(r == {'agente': 'favor', 'data': r['data'], 'texto': text} for r in rows)
        assert build_nightly_contract(environment='demo', ledger=ledger, trade_id='op:79')['licoes'] == []


def test_treino_noturno_sombra_corte_conta_repetibilidade_e_artefato():
    from contextlib import closing

    from engine.agents.memory_runtime import (fit_nightly_demo_shadow,
                                              nightly_demo_training_rows,
                                              validate_nightly_shadow_artifact)

    clock = [1796900000]
    with closing(sqlite3.connect(':memory:')) as conn:
        ledger = MemoryLedger(conn, clock=lambda: clock[0])
        base = clock[0] + 10

        def sample(op, ref, dt, known, *, won, proof=True, late_snapshot=False):
            scope = dict(broker='deriv', product='options', contract_family='rise_fall',
                         asset_class='forex', symbol='frxEURUSD', environment='demo',
                         duration_s=900, granularity_s=60, provenance_class='demo_analysis')
            clock[0] = dt + (950 if late_snapshot else 1)
            ledger.bind_operation_account(operation_id=op, account_ref=ref, environment='demo')
            ledger.capture_decision(operation_id=op, scope=scope, decided_ts=dt,
                snapshot=dict(symbol='frxEURUSD', direction='CALL', duration_s=900,
                              granularity_s=60, indicators={'rsi_14': 45 if won else 50},
                              role_readings={'entry_timer': {'ok': True}}),
                votes=[dict(agent_id='favor', status='available', direction='CALL', confidence=0.8),
                       dict(agent_id='contra', status='abstain')])
            clock[0] = known
            closed = dt + 900
            facts = dict(won=won, epoch_close=closed, profit=0.72 if won else -1.0,
                         currency='USD', payout=1.72, amount=1.0)
            evidence = (ledger.record_verified_outcome(account_id=ref, contract_id=int(op),
                        event_kind='settlement', payload=dict(facts, signal_id=op))
                        if proof else 'not_verified')
            ledger.link_operation_outcome(operation_id=op, payload=dict(facts, evidence=evidence))

        sample('1', 'fixture-a', base, base+901, won=True)
        sample('2', 'fixture-a', base+100, base+1001, won=False)
        sample('3', 'fixture-b', base+200, base+1101, won=False)
        sample('4', 'fixture-a', base+300, base+1210, won=True)
        sample('5', 'fixture-a', base+200, base+1101, won=True, proof=False)
        sample('6', 'fixture-a', base+150, base+1101, won=True, late_snapshot=True)
        opts = dict(environment='demo', account_ref='fixture-a', as_of=base+1200)
        rows = nightly_demo_training_rows(ledger, **opts)
        assert [(r[0], r[2]) for r in rows] == [(base, 1), (base+100, 0)]
        assert len(rows[0][1]) == len(rows[1][1]) and rows[0][1] != rows[1][1]
        early = dict(opts, as_of=base+950)
        assert fit_nightly_demo_shadow(ledger, **early) == {'status': 'sem_dados', 'n': 1}
        result = fit_nightly_demo_shadow(ledger, **opts)
        assert result == fit_nightly_demo_shadow(ledger, **opts)
        assert result['status'] == 'sombra' and result['n'] == 2
        assert validate_nightly_shadow_artifact(result)
        with pytest.raises(ValueError, match='artifact_digest'):
            validate_nightly_shadow_artifact(dict(result, vies=result['vies'] + 1))
        with pytest.raises(ValueError, match='feature_shape'):
            validate_nightly_shadow_artifact(dict(result, coeficientes=[]))
        with pytest.raises(ValueError, match='demo_only'):
            nightly_demo_training_rows(ledger, **dict(opts, environment='real'))


def test_treino_noturno_runner_outbox_vinculada_sem_backdate(tmp_path):
    import hashlib
    from contextlib import closing

    from engine.agents.memory_runtime import fit_nightly_runner_demo_shadow
    from engine.application.forex_demo_terminal import DDL
    from engine.execution.executor import INTENT_TABLE_SQL
    from test_v22x36f_learning import _loja, _rec

    ref = 'dot-' + 'a' * 32
    other = 'dot-' + 'b' * 32
    now = 1796957000
    records = []
    with closing(sqlite3.connect(':memory:')) as conn:
        conn.execute(DDL)
        conn.execute(INTENT_TABLE_SQL)
        conn.executescript('''CREATE TABLE signals(id, symbol, epoch, conta);
            CREATE TABLE decisions(id, signal_id, direction, payout, duration_s, stake, conta, approved);
            CREATE TABLE engine_state(key, value);
            INSERT INTO engine_state VALUES ('cut_epoch_signal_id', '0');''')
        for cid, outcome, owner, valid in ((31, 'win', ref, True), (32, 'loss', ref, True),
                                          (33, 'win', other, True), (34, 'loss', ref, False)):
            dt = now - 1800 + cid
            key, sym = f'fixture-{cid}', 'frxEURUSD'
            status, profit = ('WIN', '0.72') if outcome == 'win' else ('LOSS', '-1')
            st = dict(contract_id=cid, transaction_id=cid+10, account_ref=owner, buy_price='1',
                      sell_price='1.72' if outcome == 'win' else '0', profit=profit,
                      purchase_time=dt+1, sell_time=dt+901, status=status,
                      source='Deriv_proposal_open_contract')
            digest = hashlib.sha256(json.dumps(st, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            body = dict(environment='demo', settlement_digest=digest, settlement=st,
                        intent_key=key, decision_id=cid, signal_id=cid, symbol=sym, direction='CALL')
            if not valid:
                body['settlement']['profit'] = '-0.1'  # digest não confere
            conn.execute('INSERT INTO signals VALUES (?,?,?,?)', (cid, sym, dt, 'DEMO'))
            conn.execute('INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?)',
                         (cid, cid, 'CALL', 1.72, 900, 1.0, 'DEMO', 1))
            conn.execute('INSERT INTO order_intents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                         (key, f'{owner}:forex:{sym}', cid, key, 1.0, dt * 1000, 'settled', cid,
                          None, profit, {'WIN': 'won', 'LOSS': 'lost'}[status], st['sell_time'], digest))
            conn.execute('INSERT INTO forex_demo_terminal_outbox '
                         '(intent_key,contract_id,settlement_digest,payload) VALUES (?,?,?,?)', (key,cid,digest,json.dumps(body)))
            # registro antigo (sem settled_at, item 343): NULL de proposito
            rec = _rec(cid, 'favor', 'CALL', 'CALL', outcome, settled=dt+901)
            rec.update(decided_at=dt, profit=float(profit), cycle_id=f'{sym}:{dt-900}:{dt}',
                       indicators={'rsi_14': 40 + cid})
            records.append(rec)
            records.append(dict(rec, memory_id=f'op:{cid}:entry_timer', indicators=None,
                                agent='entry_timer', agent_kind='control', vote=None, control={'ok': True}))
        assert conn.execute('SELECT COUNT(*) FROM forex_demo_terminal_outbox').fetchone()[0] == 4
        raiz = _loja(tmp_path, records)
        trace = []
        conn.set_trace_callback(trace.append)
        artifact = fit_nightly_runner_demo_shadow(conn, raiz, environment='demo', account_ref=ref,
                                                  clock=iter((now, now+1)).__next__)
        assert artifact['status'] == 'sombra' and artifact['n'] == 2
        assert artifact['dados_ate'] == now+1
        assert all(stmt.lstrip().startswith('SELECT') for stmt in trace)
        before = fit_nightly_runner_demo_shadow(conn, raiz, environment='demo', account_ref=ref,
                                                clock=lambda: now - 1800)
        assert before == {'status': 'sem_dados', 'n': 0}
        conn.set_trace_callback(None)
        conn.execute("UPDATE engine_state SET value='31'")
        cut = fit_nightly_runner_demo_shadow(conn, raiz, environment='demo', account_ref=ref,
                                             clock=lambda: now)
        assert cut == {'status': 'sem_dados', 'n': 1}


@pytest.mark.parametrize('recommended, expected', [
    ('0.5', '0.900000000000'), ('0.899999999999', '0.900000000000'),
    ('0.90', '0.900000000000'), ('1.2', '1.200000000000'),
])
def test_supplied_nightly_weight_proposal_respects_floor(recommended, expected):
    from engine.agents.directional_contract import AGENT_IDS
    from engine.agents.memory_runtime import normalize_nightly_demo_weight_proposal

    proposed = tuple((agent, recommended) for agent in AGENT_IDS)
    weights = normalize_nightly_demo_weight_proposal(proposed, environment='demo')
    assert weights == tuple((agent, expected) for agent in AGENT_IDS)
    assert proposed == tuple((agent, recommended) for agent in AGENT_IDS)


def test_supplied_nightly_weight_proposal_does_not_drop_roles_or_accept_real():
    from engine.agents.directional_contract import AGENT_IDS
    from engine.agents.memory_runtime import normalize_nightly_demo_weight_proposal

    proposed = tuple((agent, '0.90') for agent in AGENT_IDS)
    with pytest.raises(ValueError, match='demo_only'):
        normalize_nightly_demo_weight_proposal(proposed, environment='real')
    with pytest.raises(ValueError, match='invalid_weights'):
        normalize_nightly_demo_weight_proposal(proposed[:-1], environment='demo')
    with pytest.raises(ValueError, match='invalid_weight'):
        normalize_nightly_demo_weight_proposal(proposed[:-1] + ((AGENT_IDS[-1], 'NaN'),),
                                        environment='demo')


@pytest.mark.parametrize('status', ['melhor', 'pior', 'empate', 'amostra_insuficiente', None])
def test_shadow_report_never_swaps_current_model_or_weights(status):
    from engine.agents.directional_contract import AGENT_IDS
    from engine.agents.memory_runtime import build_nightly_shadow_report

    clock = 1796864400
    active = dict(id='cerebro-atual', treinado_desde=clock-4000,
                  treinado_ate=clock-2000, dados_ate=clock-1000)
    pesos = tuple((agent, '1.00') for agent in AGENT_IDS)
    novo, atual = {'melhor': (0.4, -0.1), 'pior': (-0.1, 0.4),
                   'empate': (0.3, 0.3), 'amostra_insuficiente': (0.4, -0.1),
                   None: (None, None)}[status]
    proof = None if status is None else dict(data=clock, status=status,
        cobertura=0.5, estabilidade=0.1, nova=dict(versao='cerebro-nova',
            acuracia=0.5, n=3, retorno_liquido_por_stake=novo),
        atual=dict(versao='cerebro-atual', acuracia=0.6, n=3, retorno_liquido_por_stake=atual))
    result = build_nightly_shadow_report(environment='demo', active=active,
        active_weights=pesos, proof=proof)
    assert result['active_weights'] == pesos
    assert result['report']['cerebro_versao'] == active
    assert result['report']['cerebro_troca'] == {'status': 'sem_troca' if proof else 'sem_dados'}
    assert result['report'].get('cerebro_prova') == proof
    if proof:
        mismatched = dict(proof, atual=dict(proof['atual'], versao='cerebro-outro'))
        result = build_nightly_shadow_report(environment='demo', active=active,
            active_weights=pesos, proof=mismatched)
        assert result['report']['cerebro_troca'] == {'status': 'sem_dados'}
        assert 'cerebro_prova' not in result['report']
        assert result['active_weights'] == pesos


def test_nightly_ledger_uses_known_receipt_and_only_purchased_side():
    from engine.agents.memory_runtime import (nightly_ledger_observations,
                                              evaluate_nightly_ledger_walk_forward)
    from engine.application.forex_demo_anti_overfitting import compare_nightly_demo_fold

    with sqlite3.connect(':memory:') as conn:
        t = [1796900000]
        ledger = MemoryLedger(conn, clock=lambda: t[0])
        start = t[0] + 100
        end = start + 30
        for op, delta, account in [('1', 1, 'fixture-a'), ('2', 10, 'fixture-a'),
                                   ('3', 20, 'fixture-b'), ('4', 21, 'fixture-a'),
                                   ('5', 22, 'fixture-a'), ('6', 23, 'fixture-a')]:
            dt = start + delta
            t[0] = dt + 1
            scope = dict(broker='deriv', product='options', contract_family='rise_fall',
                         asset_class='forex', symbol='frxEURUSD', environment='demo',
                         duration_s=5, granularity_s=60, provenance_class='demo_analysis')
            ledger.bind_operation_account(operation_id=op, account_ref=account, environment='demo')
            ledger.capture_decision(operation_id=op, scope=scope, decided_ts=dt,
                snapshot=dict(symbol='frxEURUSD', direction='CALL', duration_s=5), votes=[])
            t[0] = end + (100 if op == '2' else 2)
            facts = dict(won=True, epoch_close=dt+5, profit=0.8, currency='USD',
                         payout=1.8, amount=1)
            if op != '4':
                facts['purchased_direction'] = 'PUT' if op == '5' else 'CALL'
            event = ledger.record_verified_outcome(account_id=account, contract_id=int(op),
                event_kind='settlement', payload=dict(facts, signal_id=op), captured_ts=dt+5)
            if op == '6':
                facts['purchased_direction'] = 'PUT'
            ledger.link_operation_outcome(operation_id=op, payload=dict(facts, evidence=event),
                                          captured_ts=dt+5)
        as_of = end+10
        rows = nightly_ledger_observations(ledger, environment='demo', account_ref='fixture-a',
                                           start=start, end=end, as_of=as_of)
        assert [r['case'] for r in rows] == ['1', '2', '4', '5', '6']
        assert rows[0]['known'] == end+2 and rows[0]['observed'] == {'CALL': 0.8}
        assert all(r['known'] is None and r['observed'] == {} for r in rows[1:])
        opts = dict(environment='demo', trained_through=start-10, test_start=start,
                    test_end=end, as_of=as_of, embargo_s=5, min_paired=1, min_coverage=0.2)
        proof = compare_nightly_demo_fold([dict(r, candidate='PUT', current='CALL') for r in rows], **opts)
        assert proof['status'] == 'amostra_insuficiente' and proof['n'] == 0
        proof = compare_nightly_demo_fold([dict(r, candidate='CALL', current='CALL') for r in rows], **opts)
        assert proof['status'] == 'empate' and proof['n'] == 1

        wf = evaluate_nightly_ledger_walk_forward(ledger, environment='demo', account_ref='fixture-a',
            embargo_s=5, min_paired=1, min_coverage=0.25, windows=[
                dict(trained_through=start-10, test_start=start, test_end=start+8, as_of=as_of,
                     choices={'1': ('CALL','CALL')}),
                dict(trained_through=start, test_start=start+8, test_end=end, as_of=end+101,
                     choices={'2': ('CALL','CALL')}),
            ])
        assert wf['status'] == 'empate' and wf['n'] == 2 and wf['authority'] == 'none'
