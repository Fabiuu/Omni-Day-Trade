"""Run the actual runner log writer against a private copy without starting it."""
import ast
import json
import sqlite3

import pytest
from pathlib import Path
from types import SimpleNamespace

from engine.application.forex_demo_side_projection import side_divergence_cycle_reporter


def test_side_divergence_passes_runner_allowlist_without_envelope_fields(tmp_path):
    runner = Path(__file__).resolve().parents[1] / 'scripts' / 'aceite_1_live_demo.py'
    tree = ast.parse(runner.read_text(encoding='utf-8'))
    functions = [n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == 'log_cycle']
    assert len(functions) == 1
    log_path = tmp_path / 'cycle-log.jsonl'
    with log_path.open('a', encoding='utf-8') as cycle_log:
        scope = dict(os=SimpleNamespace(environ={}), _marca_ciclo={}, _rank_borda={},
                     _cycle_line_identity=lambda: {}, utc=lambda: 1000,
                     _marca_gate_sombra=lambda safe: None,
                     marca_top_n_sombra=lambda *args: None,
                     _anexar_llm_rotas=lambda safe: None, _vigia=None,
                     cycle_log=cycle_log, json=json)
        code = compile(ast.Module(body=functions, type_ignores=[]), str(runner), 'exec')
        exec(code, scope)
        report = side_divergence_cycle_reporter(scope['log_cycle'])
        report({'event': 'unknown_event', 'account_ref': 'synthetic-account'})
        report({'event': 'purchased_side_differs_from_decision',
                'account_ref': 'synthetic-account', 'buy_raw': 'synthetic-payload',
                'contract_id': 804, 'direction': 'CALL', 'transaction_id': 901})
    assert [json.loads(line) for line in log_path.read_text().splitlines()] == [
        {'gate_reason': 'purchased_side_differs_from_decision', 'ts_epoch': 1000}]


def test_side_observer_is_inert_without_verified_account():
    from engine.application.forex_demo_side_projection import observe_demo_side

    def stop(*args):
        raise AssertionError('observer called')

    seen = []
    observe_demo_side(False, lambda ref: seen.append(ref), 'fixture', stop)
    observe_demo_side(True, lambda ref: seen.append(ref) or False, 'fixture', seen.append)
    assert seen == ['fixture']


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['on', 'off', 'observer_error'])
async def test_serial_runner_side_receipt_on_copy(tmp_path, monkeypatch, capsys, mode):
    from tests.test_golden_borda_off_byte_a_byte import _dirige_borda_fixture
    import scripts.aceite_1_live_demo as runner

    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    monkeypatch.setenv('ODT_ITEM6_PAYOUT_CONF', '0')
    if mode == 'off':
        monkeypatch.delenv('ODT_DEMO_SIDE_RECEIPT', raising=False)
    else:
        monkeypatch.setenv('ODT_DEMO_SIDE_RECEIPT', '1')
    if mode == 'observer_error':
        def fail(**fields):
            raise sqlite3.OperationalError('fixture observer failure')
        monkeypatch.setattr(runner, 'capture_forex_demo_buy_copy', fail)
        monkeypatch.setattr(runner, 'project_forex_demo_side_copy', fail)
    await _dirige_borda_fixture(tmp_path, monkeypatch, capsys, side_proof=True)
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        tables = {r[0] for r in conn.execute('SELECT name FROM sqlite_master')}
        receipt_schema = {'demo_buy_receipt_capture', 'demo_purchased_side_proof'}
        assert tables & receipt_schema == (receipt_schema if mode == 'on' else set())
        assert conn.execute("SELECT COUNT(*) FROM order_intents WHERE state='settled'").fetchone() == (1,)
        if mode == 'on':
            assert conn.execute('SELECT buy_transaction_id FROM demo_buy_receipt_capture').fetchall() == [(901,)]
            assert conn.execute('SELECT buy_transaction_id,divergence FROM demo_purchased_side_proof').fetchall() == [
                (901, 'purchased_side_differs_from_decision')]
    lines = [json.loads(line) for line in (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()]
    warnings = [row for row in lines if row.get('gate_reason') == 'purchased_side_differs_from_decision']
    assert len(warnings) == (1 if mode == 'on' else 0)
    assert all(not row.keys() & {'account_ref', 'contract_id', 'transaction_id', 'buy_raw', 'direction'}
               for row in warnings)


@pytest.mark.asyncio
async def test_parallel_runner_correlates_exact_receipt_per_contract(tmp_path, monkeypatch, capsys):
    from tests import test_v22x36zj_cadencia_paralela as parallel

    monkeypatch.setenv('ODT_DEMO_SIDE_RECEIPT', '1')
    e, e2 = parallel.E, parallel.E2
    code, buys, out = await parallel.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=parallel._feeds(),
        rx_schedule=parallel._rx_ate(e, e2), bar_schedule=((e2 - 33, e + 780),),
        poc_overrides={
            804: dict(contract_type='PUT', transaction_ids=dict(buy=901, sell=902)),
            805: dict(contract_type='CALL', transaction_ids=dict(buy=903, sell=904)),
            806: dict(contract_type='PUT', transaction_ids=dict(buy=905, sell=906)),
            807: dict(contract_type='CALL', transaction_ids=dict(buy=907, sell=908)),
            808: dict(contract_type='PUT', transaction_ids=dict(buy=909, sell=910)),
            809: dict(contract_type='CALL', transaction_ids=dict(buy=911, sell=912)),
        },
        buy_transaction_ids={804: 901, 805: 903, 806: 905, 807: 907,
                             808: 909, 809: 911},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    # sem trava de perna: 3 pares x 2 bordas = 6 contratos
    assert code == 0 and len(buys) == 6 and out['status'] == 'settled', out
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        assert conn.execute('SELECT contract_id,buy_transaction_id,purchased_direction '
            'FROM demo_purchased_side_proof ORDER BY contract_id').fetchall() == [
                (804, 901, 'PUT'), (805, 903, 'CALL'), (806, 905, 'PUT'),
                (807, 907, 'CALL'), (808, 909, 'PUT'), (809, 911, 'CALL')]
        assert conn.execute("SELECT COUNT(*) FROM order_intents WHERE state='settled'").fetchone() == (6,)
