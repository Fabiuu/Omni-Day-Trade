"""Opt-in pytest collector for synthetic item 8 DEMO timelines only."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

_SEED = 104729
_NODEID = 'tests/test_item8_demo_cadencia.py::'
_CASES = {
    _NODEID + 'test_multi_a1_grava_recusa_e_retorna_na_borda_seguinte[dois-elegiveis]': 'cadencia',
    **{
        _NODEID + f'test_resumo_stop_conta_recibos_persistidos[{phase}]': phase
        for phase in ('antes', 'entre', 'depois')
    },
}


def pytest_addoption(parser):
    parser.addoption('--item8-stop-dir', metavar='DIR',
                     help='Save only sanitized synthetic item 8 timelines to DIR.')


def pytest_configure(config):
    if (config.getoption('--item8-stop-dir') is not None
            and str(config.getoption('randomly_seed', default=None)) != str(_SEED)):
        raise pytest.UsageError(f'Item 8 timeline requires --randomly-seed={_SEED}.')


def _assert_timeline(case, report, edge_ms):
    # Same order/edge window as the cadence fixture. No equality with exact
    # ticks from a particular machine or assertions on wall-clock duration.
    assert report['receipt_count'] == 2, report
    for alias, edge in (('A', 0), ('B', edge_ms)):
        order = report['orders'][alias]
        receipt = order['receipt_persisted_ms']
        settlement = order['settlement_persisted_ms']
        assert edge <= receipt <= edge + 5_000, report
        assert settlement is None or receipt <= settlement, report
    stop = report['stop_observed_ms']
    assert stop is not None and stop >= report['orders']['B']['receipt_persisted_ms'], report
    assert report['receipt_count_at_stop'] == 2, report
    if case != 'cadencia':
        # Counts at the first observation disambiguate equal virtual ticks.
        assert report['settlement_count_at_stop'] == ('antes', 'entre', 'depois').index(case), report
    else:
        # Existing cadence fixture schedules STOP 120 s after the second edge.
        assert stop >= edge_ms + 120_000, report


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    output = item.config.getoption('--item8-stop-dir')
    case = _CASES.get(item.nodeid)
    if output is None or case is None:
        return (yield)

    from engine.application import forex_demo_dispatch_kernel as kernel
    from scripts import aceite_1_live_demo as runner

    now_ms = None
    epoch_ms = item.module.base.E * 1000
    edge_ms = (item.module.base.E2 - item.module.base.E) * 1000
    offsets = {}
    stop_observed_ms = None
    receipt_count_at_stop = settlement_count_at_stop = None
    work_root = item.funcargs['tmp_path'] / 'work'
    run = runner.run
    persist_receipt = kernel.persist_demo_buy_receipt
    apply_settlement = runner.apply_demo_profit_table
    stop_requested = runner._parada_solicitada

    async def observe_run(**deps):
        nonlocal now_ms
        now_ms = deps['now_ms']
        return await run(**deps)

    def observe_receipt(conn, *, binding, context, receipt):
        result = persist_receipt(conn, binding=binding, context=context, receipt=receipt)
        if result is True and now_ms is not None:
            offsets.setdefault(binding.key, [now_ms() - epoch_ms, None])
        return result

    def observe_settlement(**deps):
        result = apply_settlement(**deps)
        if result.get('status') == 'terminal_applied_outbox_pending' and not result['replay']:
            tracked = offsets.get(deps['binding'].key)
            if tracked is not None:
                tracked[1] = now_ms() - epoch_ms
        return result

    def observe_stop(root):
        nonlocal stop_observed_ms, receipt_count_at_stop, settlement_count_at_stop
        sentinel = stop_requested(root)
        if (root == work_root and sentinel in ('STOP', 'STOP_DONO')
                and stop_observed_ms is None and now_ms is not None):
            stop_observed_ms = now_ms() - epoch_ms
            receipt_count_at_stop = len(offsets)
            settlement_count_at_stop = sum(pair[1] is not None for pair in offsets.values())
        return sentinel

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runner, 'run', observe_run)
        patch.setattr(kernel, 'persist_demo_buy_receipt', observe_receipt)
        patch.setattr(runner, 'apply_demo_profit_table', observe_settlement)
        patch.setattr(runner, '_parada_solicitada', observe_stop)
        try:
            outcome = yield
        finally:
            # Never serialize binding keys, inputs, env, journals or other output.
            orders = list(offsets.values())
            settled = sum(pair[1] is not None for pair in orders)
            report = {
                'orders': {
                    alias: dict(receipt_persisted_ms=receipt, settlement_persisted_ms=settle)
                    for alias, (receipt, settle) in zip(('A', 'B'), orders)
                },
                'stop_observed_ms': stop_observed_ms,
                'receipt_count_at_stop': receipt_count_at_stop,
                'settlement_count_at_stop': settlement_count_at_stop,
                'receipt_count': len(orders),
                'settlement_count': settled,
                'pending_count': len(orders) - settled,
            }
            dest = Path(output)
            dest.mkdir(parents=True, exist_ok=True)
            with (dest / f'{case}.json').open('x', encoding='utf-8') as f:
                json.dump(report, f, indent=2, sort_keys=True)
                f.write('\n')
    # Keep a partial report if the test itself fails, without hiding its error.
    _assert_timeline(case, report, edge_ms)
    return outcome
