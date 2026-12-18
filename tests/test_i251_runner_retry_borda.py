"""issue 251: runner trata recusa exata de frescor como retry_borda.

E2E sintetico (harness dry, sem rede): a primeira persistencia do
unknown levanta a recusa exata de frescor; o kernel real resolve a
intent como resolved_no_buy e o runner segue sem manual_review/HALT.
Erro pre-send diferente nao entra no ramo (fail-closed intacto).
"""
import asyncio
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine.application.forex_demo_dispatch_kernel as kernel_mod
import scripts.aceite_1_live_demo as runner
import test_aceite1_live_dry_run as dry


@pytest.mark.parametrize('estado,motivo,esperado', [
    ('refused_pre_send', 'dispatch_tardio_frescor', True),
    ('refused_pre_send', 'corte_dispatch', False),
    ('refused_pre_send', None, False),
    ('written', 'dispatch_tardio_frescor', False),
    ('attempted_unknown', 'dispatch_tardio_frescor', False),
    ('not_attempted', 'dispatch_tardio_frescor', False),
])
def test_predicado_so_recusa_exata(estado, motivo, esperado):
    kernel = SimpleNamespace(dispatch_state=estado,
                             dispatch_refusal_reason=motivo)
    assert runner._dispatch_tardio_frescor(kernel) is esperado
    assert runner._dispatch_tardio_frescor(object()) is False


async def _roda(tmp_path, monkeypatch, capsys, *, erro):
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setattr(runner, '_feed_contexts', dry._fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        dry._make_role_inputs(clock))
    monkeypatch.setattr(runner, 'RECEIPT_TIMEOUT_S', 0.5)
    original = kernel_mod.persist_demo_unknown
    chamadas = {'n': 0}

    def persist_com_erro(*args, **kwargs):
        chamadas['n'] += 1
        if chamadas['n'] == 1:
            raise ValueError(erro)
        return original(*args, **kwargs)

    monkeypatch.setattr(kernel_mod, 'persist_demo_unknown',
                        persist_com_erro)

    async def fake_sleep(d):
        if d != 1:
            clock['t'] += max(d, 0.001)
        await asyncio.sleep(0)

    async def fake_pump(feeds, sf):
        return None

    ws_holder = {}
    stop_flag = {'stop': False}
    responder = asyncio.ensure_future(
        dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(
            session_factory=dry._session_factory_with(ws_holder),
            llm_factory=lambda args: dry.FakeLlm(),
            calendar_factory=lambda: None,
            sleep=fake_sleep, feed_pump=fake_pump,
            utc=lambda: clock['t'],
            now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=lambda: {s: dry.FakeFeed()
                                   for s in runner.PAIRS},
            argv=['--aceite1-live-demo', '--service', 'svc',
                  '--username', 'usr', '--pin', 'DOT_TEST',
                  '--llm-service', 'lsvc', '--llm-username', 'lusr',
                  '--db-path', str(tmp_path / 'a.sqlite'),
                  '--work-root', str(tmp_path / 'work'),
                  '--max-minutes', '60'])
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    out = capsys.readouterr().out
    linhas = [json.loads(l) for l in
              (tmp_path / 'work' / 'cycle-log.jsonl')
              .read_text().splitlines() if l.strip()]
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        estados = [r[0] for r in con.execute(
            'SELECT state FROM order_intents ORDER BY created_ms')]
    finally:
        con.close()
    return code, out, linhas, estados


@pytest.mark.asyncio
async def test_frescor_retry_sem_halt_nem_manual_review(
        tmp_path, monkeypatch, capsys):
    code, out, linhas, estados = await _roda(
        tmp_path, monkeypatch, capsys,
        erro='unknown_requires_fresh_exact_intent')
    assert code != 3, out
    assert 'manual_review' not in out
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists()
    frescor = [l for l in linhas
               if l.get('gate_reason') == 'dispatch_tardio_frescor']
    assert len(frescor) == 1, [l.get('gate_reason') for l in linhas]
    assert frescor[0].get('approved') is False
    assert estados and estados[0] == 'resolved_no_buy', estados
    assert 'unknown' not in estados, estados


@pytest.mark.asyncio
async def test_outro_erro_nao_vira_retry(tmp_path, monkeypatch, capsys):
    code, out, linhas, estados = await _roda(
        tmp_path, monkeypatch, capsys, erro='stake_binding_mismatch')
    assert code == 3, out
    assert not [l for l in linhas
                if l.get('gate_reason') == 'dispatch_tardio_frescor']
    assert 'resolved_no_buy' not in estados, estados
