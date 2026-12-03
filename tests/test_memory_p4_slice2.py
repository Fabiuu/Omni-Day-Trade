import os
import sqlite3

import pytest

from engine.agents.memory_capacity import (
    archive_month, read_archive, telemetry)
from engine.agents.memory_ledger import LedgerUnavailable, MemoryLedger

SCOPE = {'symbol': 'R_100', 'provenance_class': 'deriv_demo_broker'}
T0 = 1_700_000_000


def _open(path, t):
    return MemoryLedger(sqlite3.connect(path), clock=lambda: t[0])


def _cap(led, op, ts):
    return led.capture_decision(operation_id=op, scope=dict(SCOPE),
                                snapshot={'direction': 'CALL'}, votes=[
                                    {'agent_id': 'a', 'approve': True,
                                     'confidence': 0.5, 'rationale': 'x',
                                     'round_id': 0, 'shadow': False}],
                                decided_ts=ts)


class _FullConn:
    """Proxy: toda escrita falha como disco cheio."""
    def __init__(self, c):
        self.c = c

    def __enter__(self):
        return self.c.__enter__()

    def __exit__(self, *a):
        return self.c.__exit__(*a)

    def execute(self, sql, *a):
        if sql.lstrip().upper().startswith(("INSERT", "UPDATE")):
            raise sqlite3.OperationalError('database or disk is full')
        return self.c.execute(sql, *a)

    def __getattr__(self, n):
        return getattr(self.c, n)


def test_disco_cheio_falha_fechado_contado_e_nunca_quieto(tmp_path):
    t = [T0]
    led = _open(str(tmp_path / 'l.sqlite'), t)
    _cap(led, '1', T0)
    led.conn = _FullConn(led.conn)
    with pytest.raises(LedgerUnavailable) as e:
        _cap(led, '2', T0 + 1)
    assert e.value.code == 'memory_disk_full'
    tm = telemetry(led)
    assert tm['failed_writes'] == 1 and tm['last_failure_code'] == 'memory_disk_full'
    assert led.stats()['decision_snapshots'] == 1   # nada parcial


def test_reopen_replay_entre_decisao_outcome_link(tmp_path):
    p = str(tmp_path / 'c.sqlite')
    t = [T0]
    led = _open(p, t)
    _cap(led, 'op1', T0)
    led.conn.close()                    # fecha a conexão (NÃO é crash real)
    t[0] = T0 + 10
    led = _open(p, t)
    assert led.stats()['decision_snapshots'] == 1
    assert led.stats()['outbox_pending'] >= 0
    e = led.record_verified_outcome(
        account_id='a', contract_id=1, event_kind='settlement',
        payload={'signal_id': 'op1', 'won': True, 'epoch_close': T0 + 60})
    led.conn.close()                    # reabre entre prova e link (NÃO é crash real)
    t[0] = T0 + 20
    led = _open(p, t)
    assert led.stats()['verified_outcomes'] == 1
    led.link_operation_outcome(operation_id='op1', payload={
        'won': True, 'epoch_close': T0 + 60, 'evidence': e})
    # replay idêntico após restart: idempotente
    before = led.stats()
    _cap(led, 'op1', T0)
    led.link_operation_outcome(operation_id='op1', payload={
        'won': True, 'epoch_close': T0 + 60, 'evidence': e})
    assert led.stats() == before


def test_rollback_de_excecao_nao_deixa_parcial(tmp_path):
    t = [T0]
    led = _open(str(tmp_path / 'r.sqlite'), t)
    with pytest.raises(RuntimeError):
        with led._atomic():
            led.conn.execute(
                "INSERT INTO decision_snapshots(decision_id, operation_id,"
                " scope_key, payload, payload_sha256, captured_ts, ingested_ts)"
                " VALUES('x','x','k','{}','h',1,1)")
            raise RuntimeError('excecao no meio')
    assert led.stats()['decision_snapshots'] == 0


def test_retrieval_em_archive_verifica_hash_e_respeita_as_of(tmp_path):
    t = [T0]
    led = _open(str(tmp_path / 'a.sqlite'), t)
    _cap(led, '1', T0)
    t[0] = T0 + 500
    _cap(led, '2', T0 + 400)
    a = archive_month(led, '2023-11', str(tmp_path / 'arch'))
    r = read_archive(led, a['archive_id'], as_of=T0 + 100)
    assert r['available'] and len(r['decisions']) == 1
    assert r['hidden_after_as_of'] == 1
    assert len(read_archive(led, a['archive_id'], as_of=T0 + 10 ** 6)['decisions']) == 2
    assert led.stats()['decision_snapshots'] == 2       # raw intacto
    os.chmod(a['path'], 0o600)
    open(a['path'], 'ab').write(b'x')
    bad = read_archive(led, a['archive_id'], as_of=T0 + 10 ** 6)
    assert bad == {'available': False, 'reason': 'archive_hash_mismatch'}
    assert read_archive(led, 'nao-existe', as_of=1)['reason'] == 'archive_not_registered'


def test_archive_ingested_nulo_fica_oculto_com_razao(tmp_path):
    t = [T0]
    led = _open(str(tmp_path / 'n.sqlite'), t)
    _cap(led, '1', T0)
    led.conn.execute("UPDATE decision_snapshots SET ingested_ts=NULL")
    led.conn.commit()
    a = archive_month(led, '2023-11', str(tmp_path / 'arch'))
    r = read_archive(led, a['archive_id'], as_of=T0 + 10 ** 6)
    assert r['decisions'] == [] and r['hidden_unknown_ingest'] == 1
    assert r['bounded'] is False and r['use'] == 'diagnostic_only'


def test_orchestrator_veta_com_sqlite_full_real(tmp_path):
    """Latch do orchestrator com SQLITE_FULL REAL (max_page_count), aprovação
    forçada: veto memory_unavailable."""
    import sys
    sys.path.insert(0, 'tests')
    import asyncio
    from test_10_orquestrador import setup_db, CANDLE_NOW
    from engine.models import Mode, Vote
    from engine.orchestrator import Orchestrator

    class FakeAgent:
        name = 'favor'
        shadow = False

        async def analyze(self, candidate, context):
            return Vote('favor', True, 0.95, 'ok')

    mem_path = str(tmp_path / 'mem.sqlite')
    mem = sqlite3.connect(mem_path)
    led = MemoryLedger(mem)
    mem.execute("PRAGMA max_page_count=%d"
                % (mem.execute("PRAGMA page_count").fetchone()[0] + 40))
    for size in (3000, 300, 30):  # enche de verdade, do grande ao pequeno
        i = 0
        while True:
            try:
                mem.execute(
                    "INSERT INTO decision_snapshots(decision_id, operation_id,"
                    " scope_key, payload, payload_sha256, captured_ts,"
                    " ingested_ts) VALUES(?,?,?,?,?,?,?)",
                    (f'f{size}-{i}', 'f', 'k', 'x' * size, 'h', 1, 1))
                mem.commit()  # SQLITE_FULL desfaz a transação aberta
                i += 1
            except sqlite3.OperationalError:
                break
    mem.commit()
    conn = setup_db(tmp_path / 'cycle.sqlite')
    orch = Orchestrator(Mode.OBSERVE, clock=CANDLE_NOW, conn=conn,
                        symbols=['R_100'], agents=[FakeAgent()],
                        payout_provider=lambda s: 1.9)
    orch.memory_ledger = led
    asyncio.run(orch.run_cycle())
    assert led.failed_writes >= 1 and led.last_failure_code == 'memory_disk_full'
    assert orch._memory_blocked is True
    row = conn.execute("SELECT approved, reasons FROM decisions").fetchone()
    assert row[0] == 0 and 'memory_unavailable' in row[1]
