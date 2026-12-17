"""Capacidade + arquivo mensal + indice LIGADOS (lote C).

O ciclo noturno arquiva o mes UTC anterior completo (copia com
checksum, raw intacto), constroi/verifica o indice sidecar e mede
capacidade/telemetria, sem opt-in. Falha degrada o registro sem
bloquear o ciclo; resumo auditado sem caminho, id ou hash.
"""
import json
import sqlite3
from datetime import datetime, timezone

from engine.agents.memory_archive_index import verify_archive_index
from engine.agents.memory_capacity import list_archives
from engine.agents.memory_ledger import MemoryLedger
from engine.agents.memory_runtime import run_nightly_cycle

REF = 'dot-' + 'c' * 32
SCOPE = dict(broker='deriv', product='options', contract_family='rise_fall',
             asset_class='synthetic_index', symbol='R_100',
             environment='demo', duration_s=120, granularity_s=60,
             provenance_class='demo_analysis')


def _epoch(year, month, day, hour=0):
    return int(datetime(year, month, day, hour,
                        tzinfo=timezone.utc).timestamp())


def _op(led, op, ts, t):
    led.capture_decision(operation_id=op, scope=dict(SCOPE),
                         snapshot={'direction': 'CALL'}, votes=[],
                         decided_ts=ts)
    led.bind_operation_account(operation_id=op, account_ref=REF,
                               environment='demo', source='test_explicit')
    t[0] = ts + 100
    eid = led.record_verified_outcome(
        account_id=REF, contract_id=int(op) + 1000,
        event_kind='settlement',
        payload={'won': False, 'epoch_close': ts + 60, 'profit': -1.0,
                 'currency': 'USD', 'signal_id': op})
    led.link_operation_outcome(
        operation_id=op, payload={'won': False, 'epoch_close': ts + 60,
                                  'profit': -1.0, 'evidence': eid})


def _db(tmp_path):
    from engine.application.forex_demo_terminal import DDL
    from engine.execution.executor import INTENT_TABLE_SQL
    db = tmp_path / 'db.sqlite'
    conn = sqlite3.connect(str(db))
    conn.execute(DDL)
    conn.execute(INTENT_TABLE_SQL)
    conn.executescript(
        "CREATE TABLE signals(id, symbol, epoch, conta);"
        "CREATE TABLE decisions(id, signal_id, direction, payout,"
        " duration_s, stake, conta, approved);"
        "CREATE TABLE engine_state(key, value);"
        "INSERT INTO engine_state VALUES ('cut_epoch_signal_id', '0');")
    t = [_epoch(2027, 1, 9, 1)]
    led = MemoryLedger(conn, clock=lambda: t[0])
    _op(led, '1', _epoch(2027, 1, 9, 1), t)   # mes anterior completo
    _op(led, '2', _epoch(2027, 1, 9, 2), t)   # mes anterior completo
    _op(led, '3', _epoch(2027, 2, 9, 1), t)   # mes corrente: fora
    conn.commit()
    conn.close()
    (tmp_path / 'agents-memory').mkdir()
    return db


def _ciclo(tmp_path, db, force=False):
    return run_nightly_cycle(tmp_path, db, environment='demo',
                             account_ref=REF,
                             now_epoch=_epoch(2027, 2, 10, 5),
                             force=force)


def test_ciclo_arquiva_mes_anterior_indice_e_capacidade(tmp_path):
    db = _db(tmp_path)
    registro = _ciclo(tmp_path, db)
    memoria = registro['memoria']
    assert memoria['status'] == 'ok' and memoria['mes'] == '2027-01'
    assert memoria['linhas'] == 2 and memoria['indice_ok'] is True
    assert memoria['indice_novo'] is True
    assert memoria['operacoes'] == 3 and memoria['decisoes'] == 3
    assert isinstance(memoria['projecao_bytes'], int)
    assert memoria['disco_baixo'] is False
    assert memoria['recuperados'] == 0 and memoria['corrompidos'] == 0
    # Resumo auditado sem caminho local.
    assert str(tmp_path) not in json.dumps(registro)
    destino = tmp_path / 'agents-memory' / 'memory-archive'
    arquivos = list(destino.glob('memory-2027-01-*.jsonl'))
    assert len(arquivos) == 1
    assert len(list(destino.glob('*.idx*.sqlite'))) == 1
    # Raw intacto: arquivar e copia, nada sai do ledger.
    with sqlite3.connect(str(db)) as conn:
        assert conn.execute(
            'SELECT COUNT(*) FROM decision_snapshots').fetchone()[0] == 3
        led = MemoryLedger(conn)
        registrados = list_archives(led)
        assert [(a['month'], a['rows']) for a in registrados] == [
            ('2027-01', 2)]
        assert verify_archive_index(
            led, registrados[0]['archive_id'])['ok'] is True


def test_segunda_noite_idempotente_sem_arquivo_novo(tmp_path):
    db = _db(tmp_path)
    _ciclo(tmp_path, db)
    registro = _ciclo(tmp_path, db, force=True)
    memoria = registro['memoria']
    assert memoria['status'] == 'ok' and memoria['linhas'] == 2
    assert memoria['indice_novo'] is False
    assert memoria['indice_ok'] is True
    destino = tmp_path / 'agents-memory' / 'memory-archive'
    assert len(list(destino.glob('memory-2027-01-*.jsonl'))) == 1
    assert len(list(destino.glob('*.idx*.sqlite'))) == 1


def test_falha_no_arquivo_degrada_sem_bloquear_ciclo(tmp_path):
    db = _db(tmp_path)
    (tmp_path / 'agents-memory' / 'memory-archive').write_text('x')
    registro = _ciclo(tmp_path, db)
    assert registro['memoria']['status'] == 'erro'
    assert registro['memoria']['indice_ok'] is False
    assert registro['status'] == 'sem_dados' and registro['troca'] is False
