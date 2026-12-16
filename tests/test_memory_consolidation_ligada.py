"""Memory consolidation LIGADA (issue 342): chamador real de producao.

O ciclo noturno (ligado de fabrica no perfil do launcher) consolida o
dia UTC anterior de todos os escopos do ledger, sem opt-in. Derivacao
descritiva: nunca gate por taxa de acerto, nunca entrada de peso.
"""
import sqlite3

from engine.agents import memory_consolidation as mc
from engine.agents.memory_context import MemoryContextBuilder
from engine.agents.memory_ledger import MemoryLedger
from engine.agents.memory_runtime import run_nightly_cycle

REF = 'dot-' + 'b' * 32
SCOPE = dict(broker='deriv', product='options', contract_family='rise_fall',
             asset_class='synthetic_index', symbol='R_100',
             environment='demo', duration_s=120, granularity_s=60,
             provenance_class='demo_analysis')
DAY = 1_700_006_400  # inicio de um dia UTC


def _ledger(conn, t):
    return MemoryLedger(conn, clock=lambda: t[0])


def _op(led, op, ts, scope=None, won=None, t=None):
    led.capture_decision(operation_id=op, scope=dict(scope or SCOPE),
                         snapshot={'direction': 'CALL'}, votes=[],
                         decided_ts=ts)
    led.bind_operation_account(operation_id=op, account_ref=REF,
                               environment='demo', source='test_explicit')
    if won is None:
        return
    t[0] = ts + 100
    profit = 0.9 if won else -1.0
    eid = led.record_verified_outcome(
        account_id=REF, contract_id=int(op) + 1000,
        event_kind='settlement',
        payload={'won': won, 'epoch_close': ts + 60, 'profit': profit,
                 'currency': 'USD', 'signal_id': op})
    led.link_operation_outcome(
        operation_id=op, payload={'won': won, 'epoch_close': ts + 60,
                                  'profit': profit, 'evidence': eid})


def test_consolida_todos_os_escopos_do_dia_e_idempotente():
    t = [DAY + 10]
    led = _ledger(sqlite3.connect(':memory:'), t)
    _op(led, '1', DAY + 10, won=True, t=t)
    t[0] = DAY + 20
    _op(led, '2', DAY + 20, scope=dict(SCOPE, symbol='frxEURUSD',
                                       asset_class='forex'),
        won=False, t=t)
    t[0] = DAY + 90000  # dia seguinte: fora do periodo consolidado
    _op(led, '3', DAY + 90000, won=True, t=t)
    r = mc.consolidate_day_scopes(led, period_start=DAY,
                                  cutoff_ts=DAY + 100000, account_ref=REF)
    assert r == {'status': 'ok', 'escopos': 2, 'criadas': 2,
                 'existentes': 0, 'erros': 0, 'truncados': 0}
    s = mc.daily_stats_as_of(led, scope=SCOPE, period_start=DAY,
                             as_of=DAY + 100000, account_ref=REF)
    assert s['stats']['decisions'] == 1 and s['stats']['wins'] == 1
    # Replay identico nao cria versao nova.
    r2 = mc.consolidate_day_scopes(led, period_start=DAY,
                                   cutoff_ts=DAY + 100000, account_ref=REF)
    assert r2['criadas'] == 0 and r2['existentes'] == 2 and r2['erros'] == 0
    # Consumidor real le a derivacao no pacote de contexto.
    pacote = MemoryContextBuilder(led, account_ref=REF).package(
        role='favor', scope=SCOPE, decision_id='x', as_of=DAY + 100000)
    assert len(pacote['consolidations']) == 1
    assert pacote['consolidations'][0]['stats']['wins'] == 1


def test_sem_particao_nao_grava_nada():
    t = [DAY + 10]
    led = _ledger(sqlite3.connect(':memory:'), t)
    _op(led, '1', DAY + 10, won=True, t=t)
    r = mc.consolidate_day_scopes(led, period_start=DAY,
                                  cutoff_ts=DAY + 500)
    assert r['status'] == 'sem_particao' and r['criadas'] == 0
    assert led.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table'"
        " AND name='memory_consolidations'").fetchone() is None


def test_escopo_invalido_conta_erro_sem_derrubar_os_demais():
    t = [DAY + 10]
    led = _ledger(sqlite3.connect(':memory:'), t)
    _op(led, '1', DAY + 10, won=True, t=t)
    led.conn.execute(
        "INSERT INTO decision_snapshots VALUES('d-x','op-x','nao-json',"
        "'{}','h',?,?)", (DAY + 30, DAY + 30))
    led.conn.commit()
    r = mc.consolidate_day_scopes(led, period_start=DAY,
                                  cutoff_ts=DAY + 500, account_ref=REF)
    assert r['status'] == 'ok' and r['criadas'] == 1 and r['erros'] == 1


def test_ciclo_noturno_chama_consolidacao_de_fabrica(tmp_path):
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
    # Dia UTC anterior a noite do ciclo: decisoes liquidadas so com
    # perdas (taxa de acerto zero nao pode travar nada).
    from datetime import datetime, timezone
    noite = int(datetime(2027, 1, 10, 5, 30,
                         tzinfo=timezone.utc).timestamp())
    ontem = int(datetime(2027, 1, 9, tzinfo=timezone.utc).timestamp())
    t = [ontem + 3600]
    led = _ledger(conn, t)
    _op(led, '1', ontem + 3600, won=False, t=t)
    t[0] = ontem + 7200
    _op(led, '2', ontem + 7200, won=False, t=t)
    conn.commit()
    conn.close()
    (tmp_path / 'agents-memory').mkdir()
    registro = run_nightly_cycle(tmp_path, db, environment='demo',
                                 account_ref=REF, now_epoch=noite)
    assert registro['consolidacao']['status'] == 'ok'
    assert registro['consolidacao']['criadas'] == 1
    assert registro['consolidacao']['erros'] == 0
    # Sem dados de treino o ciclo degrada igual; consolidacao nao vira
    # gate e nenhum peso e produzido a partir dela.
    assert registro['status'] == 'sem_dados' and registro['troca'] is False
    assert registro['peso_minimo'] is None
    with sqlite3.connect(str(db)) as conn2:
        linhas = conn2.execute(
            "SELECT kind, period_start, input_count"
            " FROM memory_consolidations").fetchall()
    assert linhas == [('daily_stats', ontem, 2)]
