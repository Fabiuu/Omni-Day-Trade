"""Binding de conta no ledger: partição explícita, anti-futuro, legacy fora."""
import sqlite3

import pytest

from engine.agents import memory_consolidation as mc
from engine.agents.memory_context import MemoryContextBuilder
from engine.agents.memory_ledger import LedgerConflict, MemoryLedger

SCOPE = dict(broker='deriv', product='options', contract_family='rise_fall',
             asset_class='synthetic_index', symbol='R_100', environment='demo',
             duration_s=120, granularity_s=60, provenance_class='demo_analysis')
DAY = 1_700_006_400


def _mk(t):
    return MemoryLedger(sqlite3.connect(':memory:'), clock=lambda: t[0])


def _op(led, op, acct, ts, won, arrive, t, profit=1.0, bind=True):
    t[0] = ts
    led.capture_decision(operation_id=op, scope=dict(SCOPE),
                         snapshot={'direction': 'CALL'}, votes=[], decided_ts=ts)
    if bind:
        led.bind_operation_account(operation_id=op, account_ref=acct,
                                   environment='demo')
    t[0] = arrive
    eid = led.record_verified_outcome(
        account_id=acct, contract_id=int(op) + 1000, event_kind='settlement',
        payload={'won': won, 'epoch_close': ts + 60, 'profit': profit,
                 'currency': 'USD', 'signal_id': op})
    led.link_operation_outcome(
        operation_id=op, payload={'won': won, 'epoch_close': ts + 60,
                                  'profit': profit, 'evidence': eid})


def _stats(led, as_of, **part):
    mc.consolidate_daily(led, scope=SCOPE, period_start=DAY,
                         cutoff_ts=as_of, **part)
    return mc.daily_stats_as_of(led, scope=SCOPE, period_start=DAY,
                                as_of=as_of, **part)


def test_duas_contas_mesmo_signal_nao_se_misturam():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', 'acctA', DAY + 10, True, DAY + 100, t, 0.9)
    _op(led, '2', 'acctB', DAY + 20, False, DAY + 110, t, -1.0)
    a = _stats(led, DAY + 500, account_ref='acctA')
    b = _stats(led, DAY + 500, account_ref='acctB')
    assert a['stats']['wins'] == 1 and a['stats']['losses'] == 0
    assert b['stats']['losses'] == 1 and b['stats']['wins'] == 0
    assert a['manifest']['partition'] != b['manifest']['partition']
    assert a['manifest']['excluded_by_partition'] == 1


def test_prova_de_outra_conta_nao_satisfaz():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', 'acctA', DAY + 10, True, DAY + 100, t)
    # operação ligada à conta B, prova emitida pela conta A
    t[0] = DAY + 200
    led.capture_decision(operation_id='9', scope=dict(SCOPE),
                         snapshot={'direction': 'CALL'}, votes=[],
                         decided_ts=DAY + 200)
    led.bind_operation_account(operation_id='9', account_ref='acctB',
                               environment='demo')
    eid = led.record_verified_outcome(
        account_id='acctA', contract_id=1009, event_kind='settlement',
        payload={'won': True, 'epoch_close': DAY + 260, 'profit': 1.0,
                 'currency': 'USD', 'signal_id': '9'})
    led.link_operation_outcome(operation_id='9', payload={
        'won': True, 'epoch_close': DAY + 260, 'profit': 1.0, 'evidence': eid})
    b = _stats(led, DAY + 500, account_ref='acctB')
    assert b['stats']['wins'] == 0 and b['stats']['unavailable'] == 1


def test_legacy_sem_binding_fica_fora_e_e_contado():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', 'acctA', DAY + 10, True, DAY + 100, t)
    _op(led, '2', 'acctA', DAY + 20, True, DAY + 110, t, bind=False)
    a = _stats(led, DAY + 500, account_ref='acctA')
    assert a['stats']['operations'] == 1
    assert a['manifest']['excluded_by_partition'] == 1


def test_binding_ingerido_depois_do_as_of_nao_vale():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', 'acctA', DAY + 10, True, DAY + 100, t)  # binding em DAY+10
    b = MemoryContextBuilder(led, account_ref='acctA')
    assert b._op_in_partition('1', DAY + 50)
    assert not b._op_in_partition('1', DAY + 5)
    assert b._latest_outcome('1', DAY + 500) is not None
    assert b._latest_outcome('1', DAY + 5) is None


def test_sem_particao_nada_e_elegivel_e_consolidar_exige_particao():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', 'acctA', DAY + 10, True, DAY + 100, t)
    b = MemoryContextBuilder(led)
    assert b.partition_label() is None
    assert b._latest_outcome('1', DAY + 500) is None
    with pytest.raises(ValueError, match='account_partition_required'):
        mc.consolidate_daily(led, scope=SCOPE, period_start=DAY,
                             cutoff_ts=DAY + 500)
    with pytest.raises(ValueError):
        MemoryContextBuilder(led, account_ref='acctA', cross_account=True)


def test_cross_account_respeita_binding_e_conta_da_prova():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', 'acctA', DAY + 10, True, DAY + 100, t)
    _op(led, '2', 'acctB', DAY + 20, False, DAY + 110, t, -1.0)
    _op(led, '3', 'acctA', DAY + 30, True, DAY + 120, t, bind=False)  # legacy
    # operação 4 ligada a B com prova da conta A
    t[0] = DAY + 200
    led.capture_decision(operation_id='4', scope=dict(SCOPE),
                         snapshot={'direction': 'CALL'}, votes=[],
                         decided_ts=DAY + 200)
    led.bind_operation_account(operation_id='4', account_ref='acctB',
                               environment='demo')
    eid = led.record_verified_outcome(
        account_id='acctA', contract_id=1004, event_kind='settlement',
        payload={'won': True, 'epoch_close': DAY + 260, 'profit': 1.0,
                 'currency': 'USD', 'signal_id': '4'})
    led.link_operation_outcome(operation_id='4', payload={
        'won': True, 'epoch_close': DAY + 260, 'profit': 1.0, 'evidence': eid})
    x = _stats(led, DAY + 500, cross_account=True)
    assert x['manifest']['partition'] == 'acct:*'
    assert x['stats']['operations'] == 3          # legacy '3' fora
    assert x['stats']['wins'] == 1 and x['stats']['losses'] == 1
    assert x['stats']['unavailable'] == 1         # '4': prova de outra conta
    assert x['manifest']['excluded_by_partition'] == 1
    b = MemoryContextBuilder(led, cross_account=True)
    assert b._latest_outcome('3', DAY + 500) is None
    assert b._latest_outcome('1', DAY + 5) is None   # anti-futuro também


def test_mesmo_operation_id_outra_conta_conflita_e_prova_cruzada_nao_vale():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', 'acctA', DAY + 10, True, DAY + 100, t)
    with pytest.raises(LedgerConflict):
        led.bind_operation_account(operation_id='1', account_ref='acctB',
                                   environment='demo')
    assert MemoryContextBuilder(led, account_ref='acctB')._latest_outcome(
        '1', DAY + 500) is None


def test_replay_compara_environment_session_source_e_exige_demo():
    t = [DAY + 10]
    led = _mk(t)
    kw = dict(operation_id='1', account_ref='A', environment='demo',
              session_ref='s1', source='x')
    assert led.bind_operation_account(**kw) is True
    assert led.bind_operation_account(**kw) is False
    for k, v in (('session_ref', 's2'), ('source', 'y')):
        with pytest.raises(LedgerConflict):
            led.bind_operation_account(**{**kw, k: v})
    with pytest.raises(ValueError):
        led.bind_operation_account(operation_id='9', account_ref='A',
                                   environment='real')


def test_orchestrator_sem_conta_nao_ativa_cross_account():
    import inspect
    from engine.orchestrator import Orchestrator
    sig = inspect.signature(Orchestrator.__init__)
    assert sig.parameters['memory_cross_account'].default is False
    assert sig.parameters['memory_account_ref'].default is None


def test_backup_conta_tabela_de_bindings():
    from engine.agents import memory_capacity
    assert 'operation_account_bindings' in memory_capacity._TABLES


def test_bind_conflitante_e_replay_identico():
    t = [DAY + 10]
    led = _mk(t)
    assert led.bind_operation_account(operation_id='1', account_ref='A',
                                      environment='demo') is True
    assert led.bind_operation_account(operation_id='1', account_ref='A',
                                      environment='demo') is False
    with pytest.raises(LedgerConflict):
        led.bind_operation_account(operation_id='1', account_ref='B',
                                   environment='demo')
