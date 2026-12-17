import sqlite3
from decimal import Decimal
import pytest
from engine.risk.forex_streak import (
    record_settlement_in_tx,
    install_streak, record_settlement, read_streak,
    VALID_SYMBOLS, PAUSE_MS
)
from engine.execution.executor import install_intent_schema


@pytest.fixture
def conn(tmp_path):
    c = sqlite3.connect(tmp_path / 'streak.sqlite', isolation_level=None)
    install_intent_schema(c)
    yield c
    c.close()


def test_install_idempotent_does_not_reset_state(conn):
    install_streak(conn, 'sess1')
    # First: 2 losses
    record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    record_settlement(conn, session_id='sess1', event_id='e2', symbol='frxGBPUSD', settled_ms=2000, profit=-1)
    # Re-install should not reset
    install_streak(conn, 'sess1')
    assert read_streak(conn, 'sess1', 3000) == {'streak': 2, 'pause_until_ms': 0, 'paused': False}


def test_three_pairs_aggregated_streak_and_pause(conn):
    install_streak(conn, 'sess1')
    # 2 losses
    assert record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)['streak'] == 1
    assert record_settlement(conn, session_id='sess1', event_id='e2', symbol='frxGBPUSD', settled_ms=2000, profit=-1)['streak'] == 2
    # win resets to 0
    assert record_settlement(conn, session_id='sess1', event_id='e3', symbol='frxUSDJPY', settled_ms=3000, profit=1)['streak'] == 0
    # 5 losses -> pause at 5th
    for i in range(5):
        r = record_settlement(conn, session_id='sess1', event_id=f'e{4+i}', symbol=VALID_SYMBOLS[i % 3], settled_ms=4000+i*1000, profit=-1)
    assert r['streak'] == 5
    # v22x36q (o dono + assistente): na DEMO NAO ha pausa por
    # streak - a streak conta, mas pause_until_ms NUNCA e armado.
    assert r['pause_until_ms'] == 0
    # nenhuma leitura reporta pausa, em nenhum instante
    assert read_streak(conn, 'sess1', 9000)['paused'] is False
    assert read_streak(conn, 'sess1', 8000 + PAUSE_MS)['paused'] is False


def test_replay_idempotent_same_payload(conn):
    install_streak(conn, 'sess1')
    record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    # exact replay
    r = record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    assert r['streak'] == 1  # not incremented
    # Decimal replay
    r = record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=Decimal('-1'))
    assert r['streak'] == 1


def test_mutation_replay_rejects(conn):
    install_streak(conn, 'sess1')
    record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    with pytest.raises(ValueError, match='event_mismatch'):
        record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxGBPUSD', settled_ms=1000, profit=-1)
    with pytest.raises(ValueError, match='event_mismatch'):
        record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=2000, profit=-1)
    with pytest.raises(ValueError, match='event_mismatch'):
        record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-2)


def test_late_settlement_accepted_and_recomputed(conn):
    # Reconciliacao tardia: evento antigo entra depois de um mais novo.
    # Rejeitar travava o startup-drain de forma deterministica.
    install_streak(conn, 'sess1')
    record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=2000, profit=-1)
    r = record_settlement(conn, session_id='sess1', event_id='e2', symbol='frxGBPUSD', settled_ms=1000, profit=-1)
    assert r['streak'] == 2
    # equal timestamp allowed (ordinal tracks call order)
    r = record_settlement(conn, session_id='sess1', event_id='e3', symbol='frxGBPUSD', settled_ms=2000, profit=-1)
    assert r['streak'] == 3


def test_late_loss_before_recorded_win_recomputes_to_zero(conn):
    # Caso de campo: ganho mais novo ja gravado, perda antiga reconcilia
    # depois. Cronologico perda->ganho = streak 0, sem rejeicao.
    install_streak(conn, 'sess1')
    record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=3000, profit=1)
    r = record_settlement(conn, session_id='sess1', event_id='e2', symbol='frxGBPUSD', settled_ms=2000, profit=-1)
    assert r['streak'] == 0
    assert read_streak(conn, 'sess1', 4000)['streak'] == 0


def test_equal_epoch_ties_ordinal_call_order(conn):
    install_streak(conn, 'sess1')
    # Two settlements same timestamp, different event_ids
    record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    record_settlement(conn, session_id='sess1', event_id='e2', symbol='frxGBPUSD', settled_ms=1000, profit=-1)
    # ordinals should be 1, 2 in call arrival order
    row = conn.execute("SELECT ordinal FROM forex_streak_events WHERE session_id='sess1' ORDER BY ordinal").fetchall()
    assert [r[0] for r in row] == [1, 2]


def test_profit_nan_bool_rejected(conn):
    install_streak(conn, 'sess1')
    with pytest.raises(ValueError, match='invalid_profit'):
        record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=float('nan'))
    with pytest.raises(ValueError, match='invalid_profit'):
        record_settlement(conn, session_id='sess1', event_id='e2', symbol='frxEURUSD', settled_ms=1000, profit=float('inf'))
    with pytest.raises(ValueError, match='invalid_profit'):
        record_settlement(conn, session_id='sess1', event_id='e3', symbol='frxEURUSD', settled_ms=1000, profit=True)
    with pytest.raises(ValueError, match='invalid_profit'):
        record_settlement(conn, session_id='sess1', event_id='e4', symbol='frxEURUSD', settled_ms=1000, profit=False)


def test_two_sessions_independent(conn):
    install_streak(conn, 'sess1')
    install_streak(conn, 'sess2')
    record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    record_settlement(conn, session_id='sess1', event_id='e2', symbol='frxEURUSD', settled_ms=2000, profit=-1)
    record_settlement(conn, session_id='sess2', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    assert read_streak(conn, 'sess1', 3000)['streak'] == 2
    assert read_streak(conn, 'sess2', 3000)['streak'] == 1


def test_gain_resets_streak_without_pause(conn):
    # v22x36q (o dono + assistente): sem pausa por streak na DEMO -
    # o ganho reseta a streak e NENHUMA pausa existe para manter.
    install_streak(conn, 'sess1')
    # 5 losses (antes cruzava o limiar que armaria a pausa)
    for i in range(5):
        record_settlement(conn, session_id='sess1', event_id=f'e{i}', symbol=VALID_SYMBOLS[i % 3], settled_ms=1000+i*1000, profit=-1)
    # win resets streak; pause segue ZERO (nunca armada)
    record_settlement(conn, session_id='sess1', event_id='e5', symbol='frxEURUSD', settled_ms=6000, profit=1)
    r = read_streak(conn, 'sess1', 7000)
    assert r['streak'] == 0
    assert r['pause_until_ms'] == 0
    assert r['paused'] is False


def test_losses_keep_counting_without_pause(conn):
    # v22x36q (o dono + assistente): sem pausa por streak na DEMO -
    # nao ha 'expiry' nem ciclo novo: as perdas seguem acumulando e
    # pause_until_ms fica ZERO para sempre.
    install_streak(conn, 'sess1')
    # 5 losses (antes cruzava o limiar que armaria a pausa)
    for i in range(5):
        record_settlement(conn, session_id='sess1', event_id=f'e{i}', symbol=VALID_SYMBOLS[i % 3], settled_ms=1000+i*1000, profit=-1)
    # new loss apenas incrementa a streak (6), sem pausa alguma
    r = record_settlement(conn, session_id='sess1', event_id='e5', symbol='frxEURUSD', settled_ms=5000 + PAUSE_MS + 1000, profit=-1)
    assert r['streak'] == 6
    assert r['pause_until_ms'] == 0


def test_ddl_order_intents_unchanged(conn):
    # Ensure our DDL doesn't touch order_intents
    before = conn.execute("SELECT name, sql FROM sqlite_master WHERE name='order_intents'").fetchall()
    install_streak(conn, 'sess1')
    after = conn.execute("SELECT name, sql FROM sqlite_master WHERE name='order_intents'").fetchall()
    assert before == after


def test_tx_refuses_own_transaction(conn):
    # record_settlement uses _tx which owns BEGIN IMMEDIATE
    # If caller has open transaction, _tx should refuse
    install_streak(conn, 'sess1')
    conn.execute('BEGIN IMMEDIATE')
    with pytest.raises(RuntimeError, match='já em transação|already in transaction'):
        record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    conn.rollback()
    # After rollback, should work
    assert record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)['streak'] == 1


def test_read_streak_owns_select_tx(conn):
    install_streak(conn, 'sess1')
    record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    # read_streak owns its own SELECT transaction
    r = read_streak(conn, 'sess1', 2000)
    assert r == {'streak': 1, 'pause_until_ms': 0, 'paused': False}


def test_validation_before_mutation(conn):
    install_streak(conn, 'sess1')
    # Invalid symbol should not create event
    with pytest.raises(ValueError, match='invalid_symbol'):
        record_settlement(conn, session_id='sess1', event_id='e1', symbol='R_100', settled_ms=1000, profit=-1)
    assert conn.execute("SELECT COUNT(*) FROM forex_streak_events WHERE session_id='sess1'").fetchone()[0] == 0
    # Invalid timestamp
    with pytest.raises(ValueError, match='invalid_settled_ms'):
        record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=0, profit=-1)
    # Invalid session_id
    with pytest.raises(ValueError, match='invalid_session_id'):
        record_settlement(conn, session_id='', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    # Invalid event_id
    with pytest.raises(ValueError, match='invalid_event_id'):
        record_settlement(conn, session_id='sess1', event_id='', symbol='frxEURUSD', settled_ms=1000, profit=-1)


def test_zero_profit_leaves_streak_unchanged(conn):
    install_streak(conn, 'sess1')
    record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=-1)
    record_settlement(conn, session_id='sess1', event_id='e2', symbol='frxEURUSD', settled_ms=2000, profit=-1)
    # zero profit
    r = record_settlement(conn, session_id='sess1', event_id='e3', symbol='frxEURUSD', settled_ms=3000, profit=0)
    assert r['streak'] == 2
    r = record_settlement(conn, session_id='sess1', event_id='e4', symbol='frxEURUSD', settled_ms=4000, profit=Decimal('0'))
    assert r['streak'] == 2


def test_close_reopen_db_persists_streak(conn, tmp_path):
    # v22x36q (o dono + assistente): o que persiste e a STREAK;
    # pause_until_ms permanece ZERO (nunca armado) mesmo apos reabrir.
    db_path = tmp_path / 'persist.sqlite'
    c1 = sqlite3.connect(db_path, isolation_level=None)
    install_intent_schema(c1)
    install_streak(c1, 'sess1')
    for i in range(5):
        record_settlement(c1, session_id='sess1', event_id=f'e{i}', symbol=VALID_SYMBOLS[i % 3], settled_ms=1000+i*1000, profit=-1)
    c1.close()
    # Reopen fresh connection and module instance
    c2 = sqlite3.connect(db_path, isolation_level=None)
    install_intent_schema(c2)
    r = read_streak(c2, 'sess1', 5000 + PAUSE_MS - 1000)
    assert r['streak'] == 5
    assert r['pause_until_ms'] == 0
    assert r['paused'] is False
    r = read_streak(c2, 'sess1', 5000 + PAUSE_MS)
    assert r['streak'] == 5
    assert r['paused'] is False
    c2.close()


def test_profit_abs_cap_1e9(conn):
    install_streak(conn, 'sess1')
    with pytest.raises(ValueError, match='invalid_profit'):
        record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=1000, profit=10**9 + 1)
    with pytest.raises(ValueError, match='invalid_profit'):
        record_settlement(conn, session_id='sess1', event_id='e2', symbol='frxEURUSD', settled_ms=1000, profit=-(10**9 + 1))
    # Exactly 1e9 should work
    r = record_settlement(conn, session_id='sess1', event_id='e3', symbol='frxEURUSD', settled_ms=1000, profit=10**9)
    assert r['streak'] == 0
    r = record_settlement(conn, session_id='sess1', event_id='e4', symbol='frxEURUSD', settled_ms=2000, profit=-10**9)
    assert r['streak'] == 1


def test_timestamp_bounds(conn):
    install_streak(conn, 'sess1')
    with pytest.raises(ValueError, match='invalid_settled_ms'):
        record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=2**53 + 1, profit=-1)
    with pytest.raises(ValueError, match='invalid_now_ms'):
        read_streak(conn, 'sess1', 2**53 + 1)
    # Max valid
    r = record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD', settled_ms=2**53, profit=-1)
    assert r['streak'] == 1
    r = read_streak(conn, 'sess1', 2**53)
    assert r['streak'] == 1



def test_continues_counting_and_missing_state(conn):
    # v22x36q (o dono + assistente): sem pausa por streak na DEMO -
    # as perdas seguem acumulando (6..10) e pause_until_ms fica ZERO.
    install_streak(conn,'s')
    with pytest.raises(ValueError,match='missing_streak_state'):read_streak(conn,'absent',1000)
    for i in range(5):record_settlement(conn,session_id='s',event_id=str(i),symbol=VALID_SYMBOLS[i%3],settled_ms=1000+i,profit=-1)
    deadline=1004+PAUSE_MS
    for i in range(5):
        result=record_settlement(conn,session_id='s',event_id='next'+str(i),symbol=VALID_SYMBOLS[i%3],settled_ms=deadline+i,profit=-1)
        assert result['streak']==5+i+1
    assert result['pause_until_ms']==0
    with pytest.raises(ValueError,match='clock_before_settlement'):read_streak(conn,'s',1000)


def test_failed_insert_rolls_back_state(conn):
    install_streak(conn,'s')
    conn.execute("CREATE TRIGGER fail_event BEFORE INSERT ON forex_streak_events BEGIN SELECT RAISE(ABORT,'test'); END")
    with pytest.raises(sqlite3.IntegrityError):record_settlement(conn,session_id='s',event_id='e',symbol=VALID_SYMBOLS[0],settled_ms=1000,profit=-1)
    assert read_streak(conn,'s',1000)==dict(streak=0,pause_until_ms=0,paused=False)
    assert not conn.in_transaction


# --- Tests for record_settlement_in_tx (new function) ---

def test_record_settlement_in_tx_without_transaction_raises(conn):
    """Calling record_settlement_in_tx without an active transaction must raise RuntimeError."""
    install_streak(conn, 'sess1')
    with pytest.raises(RuntimeError, match='requires active transaction'):
        record_settlement_in_tx(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD',
                                 settled_ms=1000, profit=-1)


def test_record_settlement_in_tx_with_wrong_isolation_raises(conn):
    """Calling record_settlement_in_tx on non-autocommit connection must raise RuntimeError."""
    install_streak(conn, 'sess1')
    # Create a connection with default isolation_level (not None)
    c2 = sqlite3.connect(':memory:')
    install_intent_schema(c2)
    try:
        with pytest.raises(RuntimeError, match='requires autocommit connection'):
            record_settlement_in_tx(c2, session_id='sess1', event_id='e1', symbol='frxEURUSD',
                                     settled_ms=1000, profit=-1)
    finally:
        c2.close()


def test_record_settlement_in_tx_rollback_discards_state_and_events(conn):
    """Within BEGIN IMMEDIATE, record then ROLLBACK -> no event/state persisted."""
    install_streak(conn, 'sess1')
    conn.execute('BEGIN IMMEDIATE')
    r = record_settlement_in_tx(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD',
                                 settled_ms=1000, profit=-1)
    assert r['streak'] == 1
    conn.rollback()
    # After rollback, state should be back to initial
    assert read_streak(conn, 'sess1', 2000) == {'streak': 0, 'pause_until_ms': 0, 'paused': False}
    # No events should exist
    assert conn.execute("SELECT COUNT(*) FROM forex_streak_events WHERE session_id='sess1'").fetchone()[0] == 0


def test_record_settlement_in_tx_commit_persists_reopen(conn, tmp_path):
    """Within BEGIN IMMEDIATE, record COMMIT -> persist; reopening DB sees data."""
    db_path = tmp_path / 'persist2.sqlite'
    c1 = sqlite3.connect(db_path, isolation_level=None)
    install_intent_schema(c1)
    install_streak(c1, 'sess1')
    c1.execute('BEGIN IMMEDIATE')
    r = record_settlement_in_tx(c1, session_id='sess1', event_id='e1', symbol='frxEURUSD',
                                 settled_ms=1000, profit=-1)
    assert r['streak'] == 1
    c1.execute('COMMIT')
    c1.close()
    # Reopen fresh connection
    c2 = sqlite3.connect(db_path, isolation_level=None)
    install_intent_schema(c2)
    r = read_streak(c2, 'sess1', 2000)
    assert r['streak'] == 1
    assert r['pause_until_ms'] == 0
    assert r['paused'] is False
    assert c2.execute("SELECT COUNT(*) FROM forex_streak_events WHERE session_id='sess1'").fetchone()[0] == 1
    c2.close()


def test_record_settlement_in_tx_invalid_profit_fails_without_rollback_caller_active(conn):
    """Invalid profit fails; caller transaction remains active (no auto-rollback), caller must rollback."""
    install_streak(conn, 'sess1')
    conn.execute('BEGIN IMMEDIATE')
    with pytest.raises(ValueError, match='invalid_profit'):
        record_settlement_in_tx(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD',
                                 settled_ms=1000, profit=float('nan'))
    # Caller transaction still active
    assert conn.in_transaction
    # No event written
    assert conn.execute("SELECT COUNT(*) FROM forex_streak_events WHERE session_id='sess1'").fetchone()[0] == 0
    # Caller must rollback
    conn.rollback()


def test_record_settlement_in_tx_mismatch_fails_without_rollback_caller_active(conn):
    """Event mismatch fails; caller transaction remains active, caller must rollback."""
    install_streak(conn, 'sess1')
    conn.execute('BEGIN IMMEDIATE')
    record_settlement_in_tx(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD',
                             settled_ms=1000, profit=-1)
    with pytest.raises(ValueError, match='event_mismatch'):
        record_settlement_in_tx(conn, session_id='sess1', event_id='e1', symbol='frxGBPUSD',
                                 settled_ms=1000, profit=-1)
    # Caller transaction still active
    assert conn.in_transaction
    # First event still there (no auto-rollback of first insert)
    assert conn.execute("SELECT COUNT(*) FROM forex_streak_events WHERE session_id='sess1'").fetchone()[0] == 1
    conn.rollback()


def test_record_settlement_in_tx_trigger_abort_no_own_rollback_caller_remains_active(conn):
    """Atomic state+events via trigger ABORT: no own rollback, caller remains active, requires caller rollback."""
    install_streak(conn, 'sess1')
    # Create a trigger that aborts on insert
    conn.execute("CREATE TRIGGER fail_event BEFORE INSERT ON forex_streak_events BEGIN SELECT RAISE(ABORT,'test'); END")
    conn.execute('BEGIN IMMEDIATE')
    with pytest.raises(sqlite3.IntegrityError):
        record_settlement_in_tx(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD',
                                 settled_ms=1000, profit=-1)
    # Caller transaction still active (no auto-rollback by in_tx)
    assert conn.in_transaction
    # No event written due to ABORT
    assert conn.execute("SELECT COUNT(*) FROM forex_streak_events WHERE session_id='sess1'").fetchone()[0] == 0
    # State unchanged - check directly via SQL since transaction is still open
    row = conn.execute("SELECT streak, pause_until_ms FROM forex_streak_state WHERE session_id='sess1'").fetchone()
    assert row == (0, 0)
    # Caller must rollback
    conn.rollback()


def test_record_settlement_wrapper_rejects_already_open_transaction(conn):
    """Existing record_settlement wrapper still refuses already-open transaction (via _tx)."""
    install_streak(conn, 'sess1')
    conn.execute('BEGIN IMMEDIATE')
    with pytest.raises(RuntimeError, match='já em transação|already in transaction'):
        record_settlement(conn, session_id='sess1', event_id='e1', symbol='frxEURUSD',
                           settled_ms=1000, profit=-1)
    conn.rollback()


def test_record_settlement_in_tx_no_commit_rollback_executescript_in_body():
    """AST check: record_settlement_in_tx body must not contain .commit, .rollback, or executescript."""
    import ast
    import inspect
    source = inspect.getsource(record_settlement_in_tx)
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if node.attr in ('commit', 'rollback', 'executescript'):
                raise AssertionError(f'Forbidden call .{node.attr}() found in record_settlement_in_tx body')
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr in ('commit', 'rollback', 'executescript'):
                raise AssertionError(f'Forbidden call .{node.func.attr}() found in record_settlement_in_tx body')
            if isinstance(node.func, ast.Name) and node.func.id == 'executescript':
                raise AssertionError('Forbidden executescript() call found in record_settlement_in_tx body')


@pytest.mark.parametrize('bad',[dict(symbol='R_100'),dict(event_id=''),dict(session_id=''),dict(settled_ms=True),dict(profit='-1')])
def test_in_tx_revalidates_entire_payload(conn,bad):
    install_streak(conn,'s');conn.execute('BEGIN IMMEDIATE')
    args=dict(session_id='s',event_id='e',symbol=VALID_SYMBOLS[0],settled_ms=1000,profit=-1);args.update(bad)
    with pytest.raises(ValueError):record_settlement_in_tx(conn,**args)
    assert conn.in_transaction
    assert conn.execute('SELECT count(*) FROM forex_streak_events').fetchone()[0]==0
    conn.rollback()
