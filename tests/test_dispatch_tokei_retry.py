"""Tokei negando no guard final pre-send: retry, sem manual_review.

Guarda de calendario legitima pode fechar entre a aprovacao e o
dispatch; nada saiu no fio e a intent ja esta resolved_no_buy, entao
o episodio nao pode morrer em manual_review_unknown.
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
from engine.application.forex_decision_evidence import EvidenceBindingError
import scripts.aceite_1_live_demo as runner
import test_aceite1_live_dry_run as dry


@pytest.mark.parametrize('estado,motivo,esperado', [
    ('refused_pre_send', 'tokei_blocked', True),
    ('refused_pre_send', 'dispatch_tardio_frescor', False),
    ('refused_pre_send', None, False),
    ('written', 'tokei_blocked', False),
    ('attempted_unknown', 'tokei_blocked', False),
])
def test_predicado_so_tokei_pre_send(estado, motivo, esperado):
    kernel = SimpleNamespace(dispatch_state=estado,
                             dispatch_refusal_reason=motivo)
    assert runner._dispatch_tokei_blocked(kernel) is esperado
    assert runner._dispatch_tokei_blocked(object()) is False


@pytest.mark.asyncio
async def test_tokei_dispatch_retry_sem_manual_review(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setattr(runner, '_feed_contexts', dry._fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        dry._make_role_inputs(clock))
    monkeypatch.setattr(runner, 'RECEIPT_TIMEOUT_S', 0.5)
    original = kernel_mod.bind_dispatch_evidence
    chamadas = {'n': 0}

    def bind_com_tokei(*args, **kwargs):
        chamadas['n'] += 1
        if chamadas['n'] == 1:
            err = EvidenceBindingError('tokei_blocked')
            err.guard_reason_code = 'official_calendar'
            raise err
        return original(*args, **kwargs)

    monkeypatch.setattr(kernel_mod, 'bind_dispatch_evidence',
                        bind_com_tokei)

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
    assert code != 3, out
    assert 'manual_review' not in out
    tokei = [l for l in linhas
             if l.get('gate_reason') == 'dispatch_tokei_blocked']
    assert len(tokei) == 1, [l.get('gate_reason') for l in linhas]
    assert tokei[0].get('guard_reason') == 'official_calendar'
    assert 'tokei_events' not in tokei[0]
    assert estados and estados[0] == 'resolved_no_buy', estados
    assert 'unknown' not in estados, estados


@pytest.mark.asyncio
async def test_tokei_dispatch_high_impact_anexa_eventos_item5(
        tmp_path, monkeypatch, capsys):
    """Item 5: guard final negando por high_impact_news registra os
    tokei_events sanitizados (mesma evidencia da pre-coleta), para a
    linha dispatch_tokei_blocked ser auditavel sem reabrir o calendario.
    O evento High surge entre a aprovacao e o dispatch (lista de
    eventos compartilhada mutada no binder)."""
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setattr(runner, '_feed_contexts', dry._fake_contexts)
    clock = {'t': 1000770.0}
    eventos = [dict(title='fixture-event', currency='JPY', impact='Low',
                    forecast='', previous='',
                    sourceURL=dry.FF_CALENDAR_URL,
                    source='forex_factory', epoch=int(clock['t']))]

    chamadas = {'n': 0}

    async def role_inputs(symbol, **kwargs):
        # Depois do bloqueio no dispatch, a coleta seguinte ja ve o
        # calendario limpo e o ciclo compra/liquida como no teste acima;
        # a evidencia do dispatch le a lista capturada no 1o ciclo.
        if chamadas['n'] >= 1:
            return dict(events=[eventos[0]], broker_market_open=True,
                        usd_context=None, max_age_s=120)
        return dict(events=eventos, broker_market_open=True,
                    usd_context=None, max_age_s=120)

    monkeypatch.setattr(runner, 'collect_context_role_inputs', role_inputs)
    monkeypatch.setattr(runner, 'RECEIPT_TIMEOUT_S', 0.5)
    original = kernel_mod.bind_dispatch_evidence

    def bind_com_tokei(*args, **kwargs):
        chamadas['n'] += 1
        if chamadas['n'] == 1:
            for moeda in ('USD', 'EUR', 'GBP', 'JPY'):
                eventos.append(dict(
                    title='Evento Alto Impacto', currency=moeda,
                    impact='High', forecast='segredo-forecast',
                    previous='', sourceURL=dry.FF_CALENDAR_URL,
                    source='forex_factory', epoch=int(clock['t'])))
            err = EvidenceBindingError('tokei_blocked')
            err.guard_reason_code = 'high_impact_news'
            raise err
        return original(*args, **kwargs)

    monkeypatch.setattr(kernel_mod, 'bind_dispatch_evidence',
                        bind_com_tokei)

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
    assert code != 3, out
    assert 'manual_review' not in out
    tokei = [l for l in linhas
             if l.get('gate_reason') == 'dispatch_tokei_blocked']
    assert len(tokei) == 1, [l.get('gate_reason') for l in linhas]
    assert tokei[0].get('guard_reason') == 'high_impact_news'
    eventos_log = tokei[0].get('tokei_events')
    assert eventos_log, tokei[0]
    for ev in eventos_log:
        assert set(ev) == {'title', 'currency', 'impact', 'epoch'}
        assert ev['title'] == 'Evento Alto Impacto'
        assert ev['impact'] == 'High'
        assert ev['epoch'] == eventos[-1]['epoch']
    assert 'segredo-forecast' not in json.dumps(tokei[0])
