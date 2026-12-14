"""P1: ledger append-only — capacidade, imutabilidade, identidade, replay."""
import json
import sqlite3

import pytest

from engine.agents.memory import AgentMemoryStore
from engine.agents.memory_ledger import (LedgerConflict, LedgerUnavailable,
                                         MemoryLedger, normalize_scope_key)

SCOPE = dict(broker='deriv', product='options', contract_family='rise_fall',
             asset_class='synthetic_index', symbol='R_100', environment='demo',
             duration_s=120, granularity_s=60, provenance_class='confirmed_demo_contract')


@pytest.fixture
def ledger(tmp_path):
    return MemoryLedger(sqlite3.connect(tmp_path / 'mem.sqlite'), clock=lambda: 1_700_000_400)


def _capture(ledger, op, ts=1_700_000_000):
    return ledger.capture_decision(
        operation_id=op, scope=SCOPE,
        snapshot={'direction': 'CALL', 'price': 100.5, 'payout': 0.94,
                  'features_used': ['rsi', 'ema'], 'features_missing': ['news']},
        votes=[{'agent_id': 'favor', 'round_id': 1, 'decision': 'approve', 'confidence': 0.8},
               {'agent_id': 'contra', 'round_id': 1, 'decision': 'reject', 'confidence': 0.6},
               {'agent_id': 'risk', 'round_id': 1, 'decision': 'abstain'}],
        decided_ts=ts)


# 10,050 durable per-write SQLite commits are intentional production behavior.
# Cloud Shell fsync can exceed 60s; only this capacity test gets a 180s budget.
@pytest.mark.timeout(180)
def test_sem_teto_dez_mil(ledger):
    for i in range(10_050):
        ledger.capture_decision(operation_id=f'op-{i}', scope=SCOPE,
                                snapshot={'direction': 'CALL'}, votes=[], decided_ts=1_700_000_000 + i)
    assert ledger.stats()['decision_snapshots'] == 10_050


def test_captura_atomica_e_ids_estaveis(ledger):
    d1 = _capture(ledger, 'op-1')
    d2 = _capture(ledger, 'op-1')  # replay idempotente: mesmo decision_id, sem duplicar
    assert d1 == d2
    assert ledger.stats()['decision_snapshots'] == 1
    assert ledger.stats()['agent_votes'] == 3
    votes = ledger.votes_of(d1)
    assert [v['agent_id'] for v in votes] == ['contra', 'favor', 'risk']
    assert votes[2]['decision'] == 'abstain'  # abstenção registrada, não só vencedores
    snap = ledger.get_snapshot(d1)
    assert snap['features_missing'] == ['news'] and snap['decided_ts'] == 1_700_000_000
    assert ledger.stats()['outbox_pending'] == 1


def test_scope_key_sem_timestamps(ledger):
    k1 = normalize_scope_key(SCOPE)
    k2 = normalize_scope_key(dict(SCOPE, decided_ts=9_999_999))
    assert k1 == k2  # timestamps não fazem parte da chave


def test_outcome_verificado_pseudonimo_e_revisao(ledger):
    e1 = ledger.record_verified_outcome(account_id='VRTC123', contract_id=42,
                                        event_kind='settlement',
                                        payload={'won': True, 'epoch_close': 1_700_000_120})
    e2 = ledger.record_verified_outcome(account_id='VRTC123', contract_id=42,
                                        event_kind='settlement',
                                        payload={'won': False, 'epoch_close': 1_700_000_125,
                                                 'note': 'correcao'})
    assert e1 != e2
    rows = ledger.conn.execute(
        'SELECT revision, payload FROM verified_outcomes ORDER BY revision').fetchall()
    assert [r[0] for r in rows] == [1, 2]  # correção é revisão nova, original intacto
    assert json.loads(rows[0][1])['won'] is True
    stored = ledger.conn.execute('SELECT account_pseudonym FROM verified_outcomes').fetchone()[0]
    import hmac as _h, hashlib as _hl
    assert stored == _h.new(ledger._account_key, b'acct:VRTC123', _hl.sha256).hexdigest()[:16]
    import hashlib
    assert stored != hashlib.sha256(b'acct:VRTC123').hexdigest()[:16]  # HMAC, não SHA simples
    assert 'VRTC123' not in json.dumps(ledger.stats()) and stored != 'VRTC123'


def test_outbox_replay_apos_crash(ledger):
    _capture(ledger, 'op-1')
    done = ledger.drain_outbox(limit=20)
    assert len(done) == 1 and ledger.stats()['outbox_pending'] == 0
    assert ledger.drain_outbox(limit=20) == []  # idempotente
    _capture(ledger, 'op-2')
    with pytest.raises(ValueError):
        ledger.drain_outbox(limit=0)


def test_falha_de_escrita_fecha_com_codigo(ledger):
    ledger.conn.execute('DROP TABLE decision_snapshots')
    ledger.conn.commit()
    with pytest.raises(LedgerUnavailable) as exc:
        _capture(ledger, 'op-x')
    assert exc.value.code == 'memory_write_failed'
    assert 'decision_snapshots' not in str(exc.value)  # sem vazar detalhe interno


def test_legado_preservado(tmp_path):
    conn = sqlite3.connect(tmp_path / 'mem.sqlite')
    store = AgentMemoryStore(conn)  # migração legada primeiro
    store.store_decision(signal_id='old-1', symbol='R_100', direction='CALL',
                         regime='trend', vote=__import__('engine.models', fromlist=['Vote']).Vote('x', True, .5, 'r'))
    ledger = MemoryLedger(conn)  # migração aditiva não toca o legado
    _capture(ledger, 'op-1')
    assert store.get('old-1').signal_id == 'old-1'
    assert ledger.stats()['decision_snapshots'] == 1


def test_correcao_vinculada_sem_sobrescrita(ledger):
    d = _capture(ledger, 'op-1')
    c = ledger.record_correction(corrects_event_id=d, operation_id='op-1',
                                 kind='outcome_revision', payload={'won': False})
    row = ledger.conn.execute(
        'SELECT corrects_event_id, kind FROM trade_events WHERE event_id=?', (c,)).fetchone()
    assert row == (d, 'outcome_revision')
    assert ledger.get_snapshot(d)['direction'] == 'CALL'  # original preservado


def test_replay_identico_outcome_e_idempotente(ledger):
    a = dict(account_id='VRTC123', contract_id=42, event_kind='settlement',
             payload={'won': True, 'epoch_close': 150})
    x = ledger.record_verified_outcome(**a)
    y = ledger.record_verified_outcome(**a)
    assert x == y and ledger.stats()['verified_outcomes'] == 1
    z = ledger.record_verified_outcome(account_id='VRTC123', contract_id=42,
                                       event_kind='settlement',
                                       payload={'won': False, 'epoch_close': 150})
    assert z != x and ledger.stats()['verified_outcomes'] == 2  # correção = revisão


def test_capture_divergente_levanta_conflito(ledger):
    d = ledger.capture_decision(operation_id='op', scope=dict(SCOPE),
                                snapshot={'input': 'A'},
                                votes=[{'agent_id': 'favor', 'confidence': .8}],
                                decided_ts=100)
    d2 = ledger.capture_decision(operation_id='op', scope=dict(SCOPE),
                                 snapshot={'input': 'A'},
                                 votes=[{'agent_id': 'favor', 'confidence': .8}],
                                 decided_ts=100)
    assert d2 == d and len(ledger.votes_of(d)) == 1  # replay idêntico: nada entra
    with pytest.raises(LedgerConflict):  # snapshot divergente
        ledger.capture_decision(operation_id='op', scope=dict(SCOPE),
                                snapshot={'input': 'B'},
                                votes=[{'agent_id': 'contra', 'confidence': .2}],
                                decided_ts=100)
    with pytest.raises(LedgerConflict):  # conjunto de votos divergente
        ledger.capture_decision(operation_id='op', scope=dict(SCOPE),
                                snapshot={'input': 'A'}, votes=[], decided_ts=100)
    assert ledger.get_snapshot(d)['input'] == 'A'
    assert [v['agent_id'] for v in ledger.votes_of(d)] == ['favor']


def test_process_outbox_transacional(ledger):
    _capture(ledger, 'op-9')
    seen = []

    def handler(kind, payload):
        seen.append(kind)
        raise RuntimeError('falha no meio')

    with pytest.raises(RuntimeError):
        ledger.process_outbox(handler, limit=20)
    assert ledger.stats()['outbox_pending'] == 1  # rollback: nada marcado
    ok = ledger.process_outbox(lambda kind, payload: seen.append(kind), limit=20)
    assert len(ok) == 1 and ledger.stats()['outbox_pending'] == 0


def test_revisao_com_duas_conexoes(tmp_path):
    import sqlite3 as sql
    path = tmp_path / 'two.sqlite'
    c1, c2 = sql.connect(path), sql.connect(path)
    c2.execute('PRAGMA busy_timeout=50')
    l1, l2 = MemoryLedger(c1, clock=lambda: 100), MemoryLedger(c2, clock=lambda: 100)
    e1 = l1.record_verified_outcome(account_id='VRTC1', contract_id=7,
                                    event_kind='settlement', payload={'won': True})
    e2 = l2.record_verified_outcome(account_id='VRTC1', contract_id=7,
                                    event_kind='settlement', payload={'won': False})
    revs = c1.execute('SELECT revision FROM verified_outcomes ORDER BY revision').fetchall()
    assert [r[0] for r in revs] == [1, 2] and e1 != e2
    # lock imediato: transação de escrita aberta na c1 trava a c2 (fail-closed)
    c1.execute('BEGIN IMMEDIATE')
    c1.execute("INSERT INTO trade_events(event_id,operation_id,kind,payload,payload_sha256,corrects_event_id,captured_ts) VALUES('x','op','k','p','h',NULL,1)")
    with pytest.raises(LedgerUnavailable):
        l2.record_verified_outcome(account_id='VRTC1', contract_id=8,
                                   event_kind='settlement', payload={'won': True})
    c1.rollback()


def test_votos_divergentes_mesmo_snapshot_e_conflito():
    """Repro dev A: snapshot igual + voto alterado -> LedgerConflict."""
    import sqlite3
    import pytest as _pt
    from engine.agents.memory_ledger import LedgerConflict, MemoryLedger
    led = MemoryLedger(sqlite3.connect(':memory:'), clock=lambda: 200)
    x = led.capture_decision(operation_id='op', scope={}, snapshot={'x': 1},
                             votes=[{'agent_id': 'favor', 'approve': True}], decided_ts=100)
    with _pt.raises(LedgerConflict):
        led.capture_decision(operation_id='op', scope={}, snapshot={'x': 1},
                             votes=[{'agent_id': 'favor', 'approve': False}], decided_ts=100)
    # replay IDÊNTICO (votos iguais) segue idempotente
    y = led.capture_decision(operation_id='op', scope={}, snapshot={'x': 1},
                             votes=[{'agent_id': 'favor', 'approve': True}], decided_ts=100)
    assert x == y


def test_process_outbox_duas_conexoes_sem_duplo_handler(tmp_path):
    """Repro dev A: SELECT dentro do lock; quem perde a corrida não reprocessa."""
    import sqlite3
    from engine.agents.memory_ledger import MemoryLedger
    db = str(tmp_path / 'l.db')
    l1 = MemoryLedger(sqlite3.connect(db), clock=lambda: 200)
    l1.capture_decision(operation_id='op', scope={}, snapshot={'x': 1},
                        votes=[{'agent_id': 'a'}], decided_ts=1)
    l2 = MemoryLedger(sqlite3.connect(db), clock=lambda: 201)
    seen = []
    l1.process_outbox(lambda k, p: seen.append((k, p)))
    l2.process_outbox(lambda k, p: seen.append((k, p)))  # já processado: nada
    assert len(seen) == 1


def test_outcome_retry_atrasado_dedup():
    """Mesma regra no outcome verificado: A -> correção B -> retry de A
    deduplica A sem revisão nova."""
    import sqlite3
    from engine.agents.memory_ledger import MemoryLedger
    led = MemoryLedger(sqlite3.connect(':memory:'), clock=lambda: 200)
    a = led.record_verified_outcome(account_id='x', contract_id=1,
                                    event_kind='sell', payload={'price': 10})
    b = led.record_verified_outcome(account_id='x', contract_id=1,
                                    event_kind='sell', payload={'price': 11})
    a2 = led.record_verified_outcome(account_id='x', contract_id=1,
                                     event_kind='sell', payload={'price': 10})
    assert a2 == a and a != b
    n = led.conn.execute('SELECT COUNT(*) FROM verified_outcomes').fetchone()[0]
    assert n == 2


def test_nightly_lesson_persistence_and_conflict(tmp_path):
    db_path = str(tmp_path / "ledger_test.db")

    # Write initial record
    conn1 = sqlite3.connect(db_path)
    ledger1 = MemoryLedger(conn1)
    id1 = ledger1.record_nightly_lesson(
        trade_id="trade-001",
        agent="agent-alpha",
        lesson_date="2026-06-06",
        text="initial lesson text",
        environment="demo"
    )
    conn1.close()

    # Reopen temp SQLite file and write exact same record
    conn2 = sqlite3.connect(db_path)
    ledger2 = MemoryLedger(conn2)
    id2 = ledger2.record_nightly_lesson(
        trade_id="trade-001",
        agent="agent-alpha",
        lesson_date="2026-06-06",
        text="initial lesson text",
        environment="demo"
    )

    assert id2 == id1
    cursor = conn2.cursor()
    cursor.execute("SELECT COUNT(*) FROM nightly_lessons")
    assert cursor.fetchone()[0] == 1

    # Verify conflict with different text leaves first (raises LedgerConflict and preserves original text)
    with pytest.raises(LedgerConflict):
        ledger2.record_nightly_lesson(
            trade_id="trade-001",
            agent="agent-alpha",
            lesson_date="2026-06-06",
            text="conflicting lesson text",
            environment="demo"
        )

    cursor.execute("SELECT lesson_text FROM nightly_lessons WHERE lesson_id = ?", (id1,))
    row = cursor.fetchone()
    assert row[0] == "initial lesson text"
    assert ledger2.record_nightly_lesson(
        trade_id="trade-001", agent="agent-beta", lesson_date="2026-06-06",
        text="initial lesson text", environment="demo",
    ) != id1
    with pytest.raises(ValueError):
        ledger2.record_nightly_lesson(
            trade_id="trade-001", agent="agent-alpha", lesson_date="2026-06-06",
            text="never persisted", environment="unknown",
        )
    conn2.close()


def test_nightly_lesson_concurrent_writes(tmp_path):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    db_path = str(tmp_path / "ledger_concurrent.db")

    # Initialize schema / base connection
    init_conn = sqlite3.connect(db_path)
    MemoryLedger(init_conn)
    init_conn.close()

    barrier = threading.Barrier(2)

    def worker():
        conn = sqlite3.connect(db_path)
        try:
            ledger = MemoryLedger(conn)
            barrier.wait(timeout=5)
            return ledger.record_nightly_lesson(
                trade_id="trade-002",
                agent="agent-beta",
                lesson_date="2026-06-06",
                text="concurrent test text",
                environment="demo"
            )
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(worker), executor.submit(worker)]
        results = [f.result(timeout=10) for f in futures]

    assert len(results) == 2
    assert results[0] == results[1]

    verify_conn = sqlite3.connect(db_path)
    cursor = verify_conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM nightly_lessons")
    assert cursor.fetchone()[0] == 1
    verify_conn.close()
