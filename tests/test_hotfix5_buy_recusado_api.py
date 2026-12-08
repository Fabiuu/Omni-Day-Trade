"""Hotfix 5 (decisão registrada via assistente): recusa EXPLICITA da Deriv no BUY.

Incidente registrado: a Deriv bloqueia forex com duracao <5h entre
21:00:00 e 23:59:59 UTC (Driver, provado no cycle-log) e o BUY de GBPNZD
voltou InvalidtoBuy. O runner marcava orders_sent=1 antes de ler o recibo
e a recusa explicita caia em manual_review_unknown -> rc=3 -> HALT.

Regra: resposta de erro com codigo no slot do recibo (kernel 'written'),
SEM contract_id, PROVA a nao-compra -> resolved_no_buy automatico e o
ciclo SEGUE, sem HALT. Ambiguidade (timeout, erro sem codigo, resposta
malformada) segue o caminho manual_review de sempre (fail-closed).
"""
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from websockets.server import ServerProtocol
from websockets.protocol import OPEN

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import scripts.aceite_1_live_demo as runner
import test_aceite1_live_dry_run as dry


async def _responder_buy_erro(ws_holder, stop_flag, clock, *, codigo,
                              max_erros=1):
    """dry._responder com o BUY voltando erro da API `codigo` nas
    primeiras `max_erros` tentativas (depois compra normal)."""
    server = ServerProtocol(state=OPEN)
    state = {}
    consumed = 0
    erros = 0
    while not stop_flag['stop']:
        ws = ws_holder.get('ws')
        if ws is None:
            await asyncio.sleep(0.005)
            continue
        if ws is not state.get('ws_vivo'):
            state['ws_vivo'] = ws
            consumed = 0
        while consumed < len(ws.transport.sent):
            server.receive_data(ws.transport.sent[consumed])
            consumed += 1
        events = server.events_received()
        for ev in events:
            if not isinstance(ev.data, (str, bytes)):
                continue
            req = json.loads(ev.data)
            rid = req.get('req_id')
            if 'proposal_open_contract' in req:
                base = state.get('buy_time', int(clock['t']) - 915)
                reply = dict(req_id=rid, msg_type='proposal_open_contract',
                             echo_req=req,
                             proposal_open_contract=dict(
                                 contract_id=req['contract_id'],
                                 status='won', is_sold=1, buy_price=1,
                                 sell_price=1.9, purchase_time=base,
                                 sell_time=base + 900,
                                 transaction_ids=dict(buy=901, sell=902)))
            elif 'balance' in req:
                reply = dict(req_id=rid, msg_type='balance', echo_req=req,
                             balance=dict(balance=10000, currency='USD'))
            elif 'proposal' in req:
                reply = dict(req_id=rid, msg_type='proposal', echo_req=req,
                             proposal=dict(id='p1', ask_price=1, payout=1.9))
            elif 'buy' in req:
                if erros < max_erros:
                    erros += 1
                    reply = dict(req_id=rid, msg_type='buy', echo_req=req,
                                 error=dict(code=codigo,
                                            message='recusa fixture'))
                else:
                    state['buy_time'] = int(clock['t'])
                    reply = dict(req_id=rid, msg_type='buy', echo_req=req,
                                 buy=dict(contract_id=804, buy_price=1))
            elif 'profit_table' in req:
                base = state.get('buy_time', int(clock['t']) - 915)
                reply = dict(req_id=rid, msg_type='profit_table',
                             profit_table=dict(count=1, transactions=[dict(
                                 contract_id=804, transaction_id=902,
                                 buy_price=1, sell_price=1.9,
                                 purchase_time=base,
                                 sell_time=base + 896)]))
            else:
                continue
            sp = ServerProtocol(state=OPEN)
            sp.send_text(json.dumps(reply).encode())
            for chunk in sp.data_to_send():
                ws.data_received(chunk)
        await asyncio.sleep(0.005)


async def _roda_com_buy_erro(tmp_path, monkeypatch, capsys, *, codigo):
    monkeypatch.setattr(runner, '_feed_contexts', dry._fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        dry._make_role_inputs(clock))
    monkeypatch.setattr(runner, 'RECEIPT_TIMEOUT_S', 0.5)

    async def fake_sleep(d):
        if d != 1:
            clock['t'] += max(d, 0.001)
        await asyncio.sleep(0)

    async def fake_pump(feeds, sf):
        return None

    ws_holder = {}
    stop_flag = {'stop': False}

    async def run_with_responder(**kw):
        responder = asyncio.ensure_future(
            _responder_buy_erro(ws_holder, stop_flag, clock, codigo=codigo))
        try:
            return await runner.run(**kw)
        finally:
            stop_flag['stop'] = True
            responder.cancel()

    code = await run_with_responder(
        session_factory=dry._session_factory_with(ws_holder),
        llm_factory=lambda args: dry.FakeLlm(),
        calendar_factory=lambda: None,
        sleep=fake_sleep, feed_pump=fake_pump,
        utc=lambda: clock['t'], now_ms=lambda: int(clock['t'] * 1000),
        feeds_factory=lambda: {s: dry.FakeFeed() for s in runner.PAIRS},
        argv=['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
              '--pin', 'DOT_TEST', '--llm-service', 'lsvc',
              '--llm-username', 'lusr',
              '--db-path', str(tmp_path / 'a.sqlite'),
              '--work-root', str(tmp_path / 'work'), '--max-minutes', '60'])
    out = capsys.readouterr().out
    return code, out


def _gate_reasons(tmp_path):
    log = tmp_path / 'work' / 'cycle-log.jsonl'
    return [json.loads(l) for l in log.read_text().splitlines() if l.strip()]


def _intent_states(tmp_path):
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        return [r[0] for r in con.execute(
            'SELECT state FROM order_intents ORDER BY created_ms')]
    finally:
        con.close()


@pytest.mark.asyncio
async def test_buy_recusado_api_explicita_resolve_sem_compra_e_segue(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    # Recusa EXPLICITA (InvalidtoBuy, com codigo): prova de nao-compra.
    # A borda resolve sem compra (resolved_no_buy) e o ciclo SEGUE -
    # a borda seguinte compra e liquida, sem HALT (rc 0).
    code, out = await _roda_com_buy_erro(tmp_path, monkeypatch, capsys,
                                         codigo='InvalidtoBuy')
    # Sem HALT: o episodio sai LIMPO (rc 8 no_signal_documented, saida
    # documentada sem ordem) e o launcher spawna o proximo episodio -
    # nunca rc 3/manual_review (que e o que derrubou o motor as 18:20).
    assert code == 8, out
    final = json.loads(out)
    assert final['status'] == 'no_signal_documented', out
    assert final['orders_sent'] == 0
    linhas = _gate_reasons(tmp_path)
    recusas = [l for l in linhas
               if l.get('gate_reason') == 'buy_recusado_api']
    assert len(recusas) == 1, [l.get('gate_reason') for l in linhas]
    assert recusas[0].get('gate_erro_codigo') == 'InvalidtoBuy'
    assert recusas[0].get('approved') is False
    # O intent sai de unknown para resolved_no_buy com evidencia gravada.
    states = _intent_states(tmp_path)
    assert states == ['resolved_no_buy'], states
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        ev = con.execute('SELECT evidence FROM '
                         'unknown_resolution_evidence').fetchall()
    finally:
        con.close()
    assert len(ev) == 1 and 'InvalidtoBuy' in ev[0][0], ev


@pytest.mark.asyncio
async def test_buy_erro_sem_codigo_segue_ambiguo_e_para(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    # Erro cuja classe NAO prova a nao-compra (codigo fora do padrao
    # sanitizado -> codigo None): ambiguidade = caminho de sempre,
    # manual_review_unknown (fail-closed intacto, NUNCA vira no_buy).
    code, out = await _roda_com_buy_erro(tmp_path, monkeypatch, capsys,
                                         codigo='InvalidtoBuy!')
    assert code == 3, out
    linhas = _gate_reasons(tmp_path)
    assert not [l for l in linhas
                if l.get('gate_reason') == 'buy_recusado_api']
    assert [l for l in linhas if l.get('gate_reason') == 'dispatch_refused']
    states = _intent_states(tmp_path)
    assert 'unknown' in states, states
    assert 'resolved_no_buy' not in states, states
