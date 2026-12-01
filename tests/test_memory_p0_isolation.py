"""P0: reflexão de memória só sobre escopo verified EXATO com prova persistida.

Proxy de preço, legado sem escopo, escopo falso (environment real / broker
qualquer), escopo malformado e marcação direta SEM evidência no journal
NUNCA viram lição via settle_verified_memory. Lote interrompido retoma sem
re-marcar. Sem rede, ordens ou modelo real.
"""
import json
import sqlite3

import pytest

from engine.agents.llm import FakeLlmClient
from engine.agents.memory import AgentMemoryStore, Reflector
from engine.agents.memory_runtime import (mark_verified_journal_outcomes,
                                          settle_verified_memory,
                                          verified_settleable_ids)
from engine.models import Vote
from engine.ops.demo_guard import demo_account_ref

TEST_KEY = b'p0-test-local-key-32bytes-padded!'  # chave de teste, nunca a real

EVAL_SCOPE = dict(broker='deriv', asset_class='synthetic_index', product='options',
                  contract_family='rise_fall', symbol='R_100', environment='demo',
                  duration_s=60)
VERIFIED_SCOPE = json.dumps(EVAL_SCOPE | {'provenance_class': 'confirmed_demo_contract'},
                            sort_keys=True)
DECIDED = 1_700_000_000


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


def _decision(store, signal_id, scope, *, ts=DECIDED):
    store.store_decision(signal_id=signal_id, symbol='R_100', direction='CALL',
                         regime='trend', vote=Vote('favor', True, 0.8, 'tese'),
                         scope=scope, decided_ts=ts)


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


@pytest.mark.asyncio
async def test_proxy_com_outcome_nao_reflete(store):
    _decision(store, 'proxy#favor', json.dumps(EVAL_SCOPE | {'provenance_class': 'paper_price_proxy'}))
    store.mark_outcome('proxy#favor', 'win', resolved_ts=DECIDED + 60)
    r = await settle_verified_memory(store, FakeLlmClient('lesson'), 'm', max_calls=1)
    assert r == {'marked': [], 'settled': [], 'remaining_calls': 1, 'conflicts': []}
    assert store.get('proxy#favor').status == 'pending'


@pytest.mark.asyncio
async def test_escopo_falso_environment_real_nao_reflete(store):
    # repro dev A: provenance verified mas broker/product/ambiente quaisquer
    falso = dict(broker='anything', asset_class='anything', product='anything',
                 contract_family='anything', symbol='R_100', environment='real',
                 duration_s=120, provenance_class='confirmed_demo_contract')
    _decision(store, '100', json.dumps(falso))
    store.mark_outcome('100', 'win', resolved_ts=DECIDED + 120)
    r = await settle_verified_memory(store, FakeLlmClient('lesson'), 'm', max_calls=1)
    assert r['settled'] == []
    assert store.get('100').status == 'pending'


@pytest.mark.asyncio
async def test_legado_e_marcacao_direta_sem_prova_nao_refletem(store):
    _decision(store, 'legacy-1', 'legacy_unscoped')
    store.mark_outcome('legacy-1', 'win', resolved_ts=DECIDED + 60)
    _decision(store, 'sem-prova', VERIFIED_SCOPE)
    store.mark_outcome('sem-prova', 'win', resolved_ts=DECIDED + 60)  # sem join
    assert verified_settleable_ids(store) == []
    r = await settle_verified_memory(store, FakeLlmClient('lesson'), 'm', max_calls=2)
    assert r['settled'] == []
    assert store.get('legacy-1').status == 'pending'
    assert store.get('sem-prova').status == 'pending'


@pytest.mark.asyncio
async def test_misto_so_verified_com_prova_reflete(store):
    _decision(store, 'proxy#favor', json.dumps(EVAL_SCOPE | {'provenance_class': 'paper_price_proxy'}))
    store.mark_outcome('proxy#favor', 'win', resolved_ts=DECIDED + 60)
    _decision(store, 'legacy-1', 'legacy_unscoped')
    store.mark_outcome('legacy-1', 'win', resolved_ts=DECIDED + 60)
    _decision(store, '1', VERIFIED_SCOPE)
    _proof(store, '1', 99)
    r = await settle_verified_memory(store, FakeLlmClient('lesson'), 'm', max_calls=2)
    assert r['settled'] == ['1'] and r['marked'] == ['1']
    assert store.get('1').status == 'settled'
    assert store.get('proxy#favor').status == 'pending'
    assert store.get('legacy-1').status == 'pending'


@pytest.mark.asyncio
async def test_lote_interrompido_retoma_sem_remark(store):
    _decision(store, '1', VERIFIED_SCOPE)
    _proof(store, '1', 99)
    _decision(store, '2', VERIFIED_SCOPE, ts=DECIDED + 10)
    _proof(store, '2', 100)
    assert mark_verified_journal_outcomes(store, limit=2) == ['1', '2']
    # "crash": reflexão não rodou; próxima rodada retoma os já marcados
    r1 = await settle_verified_memory(store, FakeLlmClient('lesson'), 'm', max_calls=1)
    assert r1['settled'] == ['1'] and r1['marked'] == []
    r2 = await settle_verified_memory(store, FakeLlmClient('lesson'), 'm', max_calls=1)
    assert r2['settled'] == ['2'] and r2['marked'] == []


@pytest.mark.asyncio
async def test_escopo_malformado_rejeitado(store):
    _decision(store, 'bad-dur', json.dumps(EVAL_SCOPE | {'duration_s': '60',
                                                         'provenance_class': 'confirmed_demo_contract'}))
    _decision(store, 'bad-json', '{nao-json')
    _decision(store, 'bad-fam', json.dumps(EVAL_SCOPE | {'contract_family': 'higher_lower',
                                                         'provenance_class': 'confirmed_demo_contract'}))
    for sid in ('bad-dur', 'bad-json', 'bad-fam'):
        store.mark_outcome(sid, 'win', resolved_ts=DECIDED + 60)
    assert verified_settleable_ids(store) == []


@pytest.mark.asyncio
async def test_outcome_contraditorio_nunca_reflete(store):
    # repro dev A: prova broker won=True, memória marcada 'loss' -> conflito,
    # NÃO vira lição; conflito é alertado, nunca silenciado.
    _decision(store, '1', VERIFIED_SCOPE)
    _proof(store, '1', 99, won=True)
    store.mark_outcome('1', 'loss', resolved_ts=DECIDED + 60)
    r = await settle_verified_memory(store, FakeLlmClient('lesson'), 'm', max_calls=1)
    assert r['settled'] == []
    assert r['conflicts'] == [{'signal_id': '1', 'stored': 'loss', 'proven': 'win'}]
    assert store.get('1').status == 'pending'


@pytest.mark.asyncio
async def test_settle_pending_allowlist_estrita(store):
    _decision(store, 'a-1', VERIFIED_SCOPE)
    store.mark_outcome('a-1', 'win', resolved_ts=DECIDED + 60)
    _decision(store, 'a-2', 'legacy_unscoped')
    store.mark_outcome('a-2', 'win', resolved_ts=DECIDED + 60)
    settled = await store.settle_pending(Reflector(FakeLlmClient('lesson'), 'm'),
                                         limit=5, eligible_ids=['a-1'])
    assert settled == ['a-1']
    assert store.get('a-2').status == 'pending'
    assert await store.settle_pending(Reflector(FakeLlmClient('lesson'), 'm'),
                                      limit=5, eligible_ids=[]) == []


@pytest.mark.asyncio
async def test_settlement_verificado_alimenta_ledger(store):
    """P2 e2e parcial: settle_verified com ledger grava outcome verificado +
    operation_outcome ligado; replay não duplica."""
    from engine.agents.memory_ledger import MemoryLedger
    from engine.agents.memory_runtime import link_verified_outcomes_to_ledger
    _decision(store, '1', VERIFIED_SCOPE)
    _proof(store, '1', 777, won=True)
    ledger = MemoryLedger(store.conn, clock=lambda: 1_700_000_500)
    # caminho NORMAL (P2): a decisão existe no ledger novo, sem agent_memory
    ledger.capture_decision(operation_id='1', scope=json.loads(VERIFIED_SCOPE),
                            snapshot={'direction': 'CALL'}, votes=[],
                            decided_ts=DECIDED)
    linked = link_verified_outcomes_to_ledger(store, ledger)
    assert linked == ['1']
    assert ledger.conn.execute(
        "SELECT COUNT(*) FROM verified_outcomes WHERE contract_id=777").fetchone()[0] == 1
    row = ledger.conn.execute(
        "SELECT payload FROM trade_events WHERE operation_id='1'"
        " AND kind='operation_outcome'").fetchone()
    assert row is not None and '"won":true' in row[0].replace(' ', '')
    # dedupe: já ligados não consomem o lote (cursor avança, sem reprocessar)
    assert link_verified_outcomes_to_ledger(store, ledger) == []
    assert ledger.conn.execute(
        "SELECT COUNT(*) FROM trade_events WHERE kind='operation_outcome'").fetchone()[0] == 1


def test_link_pelo_caminho_normal_sem_agent_memory(tmp_path):
    """P2 e2e pelo caminho normal: SEM linha em agent_memory, o settlement
    verificado (journal/orders/signals) alcança o ledger via snapshots."""
    import sqlite3 as sq
    from engine.agents.memory_ledger import MemoryLedger
    from engine.agents.memory_runtime import link_verified_outcomes_to_ledger
    conn = sq.connect(tmp_path / 'm.sqlite')
    conn.executescript(
        'CREATE TABLE decisions(id INTEGER, signal_id INTEGER);'
        'CREATE TABLE orders(decision_id INTEGER, contract_id INTEGER, status TEXT, duration_s INTEGER);'
        'CREATE TABLE signals(id INTEGER, symbol TEXT);'
        "CREATE TABLE engine_state(key TEXT PRIMARY KEY, value TEXT);INSERT INTO engine_state VALUES('cut_epoch_signal_id','0');"
        'CREATE TABLE journal(id INTEGER, ts INTEGER, kind TEXT, payload TEXT);')
    ledger = MemoryLedger(conn, clock=lambda: 1_700_000_500)
    ledger.capture_decision(operation_id='1', scope=json.loads(VERIFIED_SCOPE),
                            snapshot={'direction': 'CALL'}, votes=[],
                            decided_ts=DECIDED)
    eval_scope = dict(EVAL_SCOPE, symbol='R_100', duration_s=60)
    conn.execute('INSERT INTO signals VALUES(?,?)', (1, 'R_100'))
    conn.execute('INSERT INTO decisions VALUES(?,?)', (1001, 1))
    conn.execute('INSERT INTO orders VALUES(?,?,?,?)', (1001, 888, 'won', 60))
    conn.execute('INSERT INTO journal VALUES(?,?,?,?)',
                 (1, (DECIDED + 70) * 1000, 'result',
                  json.dumps(dict(contract_id=888, won=True,
                                  epoch_close=DECIDED + 60, profit=0.95,
                                  currency='USD', payout=0.95, amount=1.0,
                                  source_adapter_origin='deriv_demo_broker',
                                  account_ref=demo_account_ref('VRTC9999', TEST_KEY),
                                  evaluation_scope=eval_scope))))
    conn.commit()
    linked = link_verified_outcomes_to_ledger(conn, ledger)
    assert linked == ['1']
    out = ledger.conn.execute(
        "SELECT payload FROM trade_events WHERE operation_id='1'"
        " AND kind='operation_outcome'").fetchone()[0]
    assert '"profit":0.95' in out and '"currency":"USD"' in out
    # conta NUNCA crua: pseudônimo HMAC do loginid verificado
    row = ledger.conn.execute(
        "SELECT account_pseudonym, payload FROM verified_outcomes"
        " WHERE contract_id=888").fetchone()
    assert 'VRTC9999' not in row[1] and len(row[0]) == 16
    # lote seguinte não reprocessa (dedupe avança o cursor)
    assert link_verified_outcomes_to_ledger(conn, ledger) == []


def _link_fixture(conn, ops, *, clock_ts=DECIDED + 500, scope=None,
                  account=True):
    """Monta N operações COMPLETAS e válidas (snapshot P2 + decisions/orders/
    signals/journal) prontas para o link. scope=None usa o escopo verificado."""
    from engine.agents.memory_ledger import MemoryLedger
    ledger = MemoryLedger(conn, clock=lambda: clock_ts)
    escopo = json.loads(VERIFIED_SCOPE) if scope is None else scope
    for i in ops:
        ledger.capture_decision(operation_id=str(i), scope=escopo,
                                snapshot={'direction': 'CALL'}, votes=[],
                                decided_ts=DECIDED)
        conn.execute('INSERT INTO signals VALUES(?,?)', (i, 'R_100'))
        conn.execute('INSERT INTO decisions VALUES(?,?)', (i, i))
        conn.execute('INSERT INTO orders VALUES(?,?,?,?)', (i, 100 + i, 'won', 60))
        result = dict(contract_id=100 + i, won=True, epoch_close=DECIDED + 60,
                      evaluation_scope=dict(EVAL_SCOPE, symbol='R_100',
                                            duration_s=60),
                      source_adapter_origin='deriv_demo_broker')
        if account:
            result['account_ref'] = demo_account_ref('VRTC9999', TEST_KEY)
        conn.execute('INSERT INTO journal VALUES(?,?,?,?)',
                     (i, (DECIDED + 70) * 1000, 'result', json.dumps(result)))
    conn.commit()
    return ledger


def test_link_33_ops_sem_starvation(tmp_path):
    """Repro dev A (cross join 33 ops): batches sucessivos ligam TODAS as 33 —
    20 + 13, sem produto cruzado nem cursor parado."""
    conn = sqlite3.connect(tmp_path / 'm.sqlite')
    conn.executescript(
        'CREATE TABLE decisions(id INTEGER, signal_id INTEGER);'
        'CREATE TABLE orders(decision_id INTEGER, contract_id INTEGER, status TEXT, duration_s INTEGER);'
        'CREATE TABLE signals(id INTEGER, symbol TEXT);'
        "CREATE TABLE engine_state(key TEXT PRIMARY KEY, value TEXT);INSERT INTO engine_state VALUES('cut_epoch_signal_id','0');"
        'CREATE TABLE journal(id INTEGER, ts INTEGER, kind TEXT, payload TEXT);')
    from engine.agents.memory_runtime import link_verified_outcomes_to_ledger
    ledger = _link_fixture(conn, range(1, 34))
    batches = [link_verified_outcomes_to_ledger(conn, ledger) for _ in range(4)]
    assert len(batches[0]) == 20 and len(batches[1]) == 13
    assert batches[2] == [] and batches[3] == []
    total = ledger.conn.execute(
        "SELECT COUNT(*) FROM trade_events WHERE kind='operation_outcome'"
    ).fetchone()[0]
    assert total == 33


def test_link_sem_binding_de_conta_alerta_e_rejeita(tmp_path):
    """Sem account_ref autenticado NÃO entra: missing com alerta, nunca
    identidade compartilhada 'demo' inventada."""
    conn = sqlite3.connect(tmp_path / 'm.sqlite')
    conn.executescript(
        'CREATE TABLE decisions(id INTEGER, signal_id INTEGER);'
        'CREATE TABLE orders(decision_id INTEGER, contract_id INTEGER, status TEXT, duration_s INTEGER);'
        'CREATE TABLE signals(id INTEGER, symbol TEXT);'
        "CREATE TABLE engine_state(key TEXT PRIMARY KEY, value TEXT);INSERT INTO engine_state VALUES('cut_epoch_signal_id','0');"
        'CREATE TABLE journal(id INTEGER, ts INTEGER, kind TEXT, payload TEXT);')
    from engine.agents.memory_runtime import link_verified_outcomes_to_ledger
    ledger = _link_fixture(conn, [1], account=False)
    alerts = []
    linked = link_verified_outcomes_to_ledger(conn, ledger, alerts=alerts)
    assert linked == []
    assert alerts == [{'contract_id': 101, 'reason': 'missing_account_binding'}]
    assert ledger.conn.execute(
        "SELECT COUNT(*) FROM trade_events WHERE kind='operation_outcome'"
    ).fetchone()[0] == 0


def test_link_scope_snapshot_incompativel_nao_herda(tmp_path):
    """Fixture/paper/outro mercado com MESMO operation id NÃO herda resultado
    DEMO: scope_key do snapshot precisa ser compatível com o contrato."""
    conn = sqlite3.connect(tmp_path / 'm.sqlite')
    conn.executescript(
        'CREATE TABLE decisions(id INTEGER, signal_id INTEGER);'
        'CREATE TABLE orders(decision_id INTEGER, contract_id INTEGER, status TEXT, duration_s INTEGER);'
        'CREATE TABLE signals(id INTEGER, symbol TEXT);'
        "CREATE TABLE engine_state(key TEXT PRIMARY KEY, value TEXT);INSERT INTO engine_state VALUES('cut_epoch_signal_id','0');"
        'CREATE TABLE journal(id INTEGER, ts INTEGER, kind TEXT, payload TEXT);')
    from engine.agents.memory_runtime import link_verified_outcomes_to_ledger
    # snapshot diz outro símbolo (outro mercado); journal é de R_100 DEMO
    escopo_errado = dict(json.loads(VERIFIED_SCOPE), symbol='BTCUSD')
    ledger = _link_fixture(conn, [1], scope=escopo_errado)
    assert link_verified_outcomes_to_ledger(conn, ledger) == []
    # ambiente fixture também reprova
    escopo_fixture = dict(json.loads(VERIFIED_SCOPE), environment='fixture')
    ledger2 = _link_fixture(conn, [2], scope=escopo_fixture)
    assert link_verified_outcomes_to_ledger(conn, ledger2) == []


def test_e2e_executor_contrato_offline_alimenta_ledger(tmp_path):
    """Contrato OFFLINE ponta a ponta (FakeClient através do guarda real,
    SEM rede/broker): o Executor lê a proveniência do adapter e grava o
    journal (origin + evaluation_scope + account_ref na FONTE) e o link P2
    consome sem nenhuma injeção posterior de escopo ou conta."""
    import asyncio
    import time

    from engine.agents.memory_ledger import MemoryLedger
    from engine.agents.memory_runtime import link_verified_outcomes_to_ledger
    from engine.execution.executor import Executor
    from engine.models import (Candidate, Decision, Direction, Regime,
                               SignalSet, Vote)
    from engine.storage.db import connect

    class FakeClient:
        def __init__(self, close_epoch, profit):
            self.contract_replies = [
                {"proposal_open_contract": {
                    "contract_id": 77, "is_sold": 1, "status": "won" if profit > 0 else "lost",
                    "profit": profit, "sell_time": close_epoch},
                 "subscription": {"id": "sub-1"}}]
            self._feed = None

        async def call(self, request):
            if "proposal" in request:
                return {"proposal": {"id": "p-1", "ask_price": 0.5}}
            if "buy" in request:
                return {"buy": {"contract_id": 77, "buy_price": 0.5,
                                "purchase_time": 1700000000,
                                "start_time": 1700000001}}
            if "forget" in request:
                return {"forget": 1}
            raise AssertionError(request)

        async def subscribe_channel(self, request):
            queue = asyncio.Queue()

            async def feed():
                while self.contract_replies:
                    await queue.put(self.contract_replies.pop(0))

            self._feed = asyncio.create_task(feed())
            return (1, queue)

        def drop_channel(self, req_id):
            if self._feed is not None:
                self._feed.cancel()
                self._feed = None

        async def forget_once(self, subscription_id):
            pass

    from engine.ops.demo_guard import guard_deriv_client
    now = int(time.time())
    conn = connect(str(tmp_path / 'rt.sqlite'))
    from engine.execution.executor import install_intent_schema
    install_intent_schema(conn)  # F16: executor so verifica o schema, partida instala
    conn.execute("INSERT INTO signals (symbol, epoch, regime, indicators)"
                 " VALUES ('R_100', ?, 'trend', '{}')", (now - 200,))
    signal_id = conn.execute("SELECT id FROM signals").fetchone()[0]
    conn.execute("INSERT INTO decisions (signal_id, direction, payout,"
                 " duration_s, approved, stake, reasons)"
                 " VALUES (?, 'CALL', 0.9, 60, 1, 0.5, '[]')", (signal_id,))
    conn.execute("INSERT INTO votes (signal_id, agent_name, approve,"
                 " confidence, rationale) VALUES (?, 'agent-a', 1, 0.8, 'ok')",
                 (signal_id,))
    conn.commit()
    decision = Decision(Candidate(SignalSet('R_100', now - 200,
                                            regime=Regime.TREND),
                                  Direction.CALL, 0.9, 60),
                        [Vote('agent-a', True, 0.8, 'ok')], True, 0.5)
    client = FakeClient(close_epoch=now - 5, profit=0.95)
    # proveniência emitida pelo GUARDA (fronteira), como em produção
    guarded = guard_deriv_client(  # t1f (registro:15): prova exigida
        client, environment='demo', loginid='VRTC9999',
        session_proof=dict(authenticated=True, is_virtual=1,
                           loginid='VRTC9999', currency='USD'))
    executor = Executor(guarded, conn)
    order = asyncio.run(executor.execute(decision))
    asyncio.run(executor.wait_result(order))
    # journal gravado PELO EXECUTOR carrega origem + escopo + conta da sessão
    row = conn.execute("SELECT payload FROM journal WHERE kind='result'"
                       " ORDER BY id DESC").fetchone()
    result = json.loads(row[0])
    assert result['source_adapter_origin'] == 'deriv_demo_broker'
    assert result['evaluation_scope']['environment'] == 'demo'
    assert result['evaluation_scope']['symbol'] == 'R_100'
    assert result['account_ref'].startswith('vrtc-')
    assert 'VRTC9999' not in json.dumps(result)  # nunca loginid cru
    # ledger P2: captura da decisão (caminho normal) + link consome o journal
    ledger = MemoryLedger(conn)
    ledger.capture_decision(operation_id=str(signal_id),
                            scope=json.loads(VERIFIED_SCOPE),
                            snapshot={'direction': 'CALL'}, votes=[],
                            decided_ts=now - 200)
    linked = link_verified_outcomes_to_ledger(conn, ledger)
    assert linked == [str(signal_id)]
    out = ledger.conn.execute(
        "SELECT payload FROM trade_events WHERE kind='operation_outcome'"
    ).fetchone()[0]
    assert '"won":true' in out.replace(' ', '')
    assert '"profit":0.95' in out


def test_fixture_nunca_vira_memoria_verificada(tmp_path):
    """Repro dev A (review-cf1-fixture): resultado de FIXTURE com horários
    sintéticos coerentes NUNCA vira outcome verificado de corretora — a
    origem synthetic_fixture é separada na fonte e rejeitada no join."""
    import asyncio
    import sys
    import time
    sys.path.insert(0, 'tests')
    from test_234_demo_execution_harness import HarnessTests
    from engine.agents.memory_ledger import MemoryLedger
    from engine.agents.memory_runtime import link_verified_outcomes_to_ledger

    async def main():
        t = HarnessTests()
        t.setUp()
        try:
            now = int(time.time())
            orig = t.client.call

            async def call(r):
                x = await orig(r)
                if 'buy' in r:
                    x['buy']['start_time'] = now - 120
                if 'proposal_open_contract' in r:
                    x['proposal_open_contract']['sell_time'] = now - 60
                return x
            t.client.call = call
            decision = await t.decision(1)
            scope = dict(json.loads(VERIFIED_SCOPE),
                         provenance_class='demo_analysis')
            ledger = MemoryLedger(t.conn)
            ledger.capture_decision(operation_id='1', scope=scope,
                                    snapshot={}, votes=[], decided_ts=now - 200)
            report = await t.h.run(decision)
            assert report['evidence_kind'] == 'synthetic_fixture'
            assert report['broker_settlement_verified'] is False
            # o journal do fixture carrega a origem separada, sem escopo DEMO
            row = t.conn.execute(
                "SELECT payload FROM journal WHERE kind='result'"
                " ORDER BY id DESC").fetchone()
            result = json.loads(row[0])
            assert result['source_adapter_origin'] == 'synthetic_fixture'
            assert 'evaluation_scope' not in result
            assert 'account_ref' not in result
            linked = link_verified_outcomes_to_ledger(t.conn, ledger)
            assert linked == []
            assert ledger.stats()['verified_outcomes'] == 0
        finally:
            t.tearDown()
    asyncio.run(main())
