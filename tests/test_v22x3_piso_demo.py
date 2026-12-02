"""v22x3 (commit 8): single-flight nas recusas pos-selecao (DRY 00:45)
e override DEMO do piso 1.75 (decisão registrada).

Caso real do DRY 2a23b84 (borda 00:45): payout 1.69 < 1.75 recusou
correto, mas a borda NAO foi marcada decidida e a MESMA cycle_id foi
recoletada (2a coleta caiu no_quorum com sintese model_unavailable).
"""
import argparse
import asyncio
import json
import sqlite3
from decimal import Decimal

import pytest
from websockets.protocol import OPEN
from websockets.server import ServerProtocol

import test_aceite1_live_dry_run as f
from scripts.aceite_1_live_demo import (_payout_override_demo,
                                        _perfil_demo96_ativo)

runner = f.runner


def _args(**kw):
    base = dict(perfil_demo_96=False)
    base.update(kw)
    return argparse.Namespace(**base)


def test_perfil_so_com_flag_e_conta_demo():
    assert _perfil_demo96_ativo(_args(perfil_demo_96=True), 'DEMO') is True
    for conta in ('REAL', None, 'UNKNOWN', ''):
        assert _perfil_demo96_ativo(_args(perfil_demo_96=True), conta) is False
    assert _perfil_demo96_ativo(_args(), 'DEMO') is False


class _FeedP:
    """Feed com payout conhecido para _candidatos_universo."""

    def __init__(self, payout):
        self._odt_gross_payout = payout

    def snapshot(self, utc, mono):
        return dict(snapshot_status='available', candle_batch=None,
                    tick_age_s=1, candle_age_s=1)


def test_override_exige_perfil_e_todos_abaixo():
    feeds = {'frxEURUSD': _FeedP(Decimal('1.69')),
             'frxGBPUSD': _FeedP(Decimal('1.70'))}
    kw = dict(utc=lambda: 1700003600, monotonic=lambda: 1.0)
    demo = dict(conta_confirmada='DEMO')
    assert _payout_override_demo(_args(perfil_demo_96=True),
                                 list(feeds), feeds, **kw, **demo) is True
    # v22x4 (Driver gate 01:33): conta vem do caller; sem confirmacao
    # (None) ou REAL = piso duro MESMO com a flag ligada
    assert _payout_override_demo(_args(perfil_demo_96=True),
                                 list(feeds), feeds, **kw) is False
    assert _payout_override_demo(_args(perfil_demo_96=True),
                                 list(feeds), feeds,
                                 conta_confirmada='REAL', **kw) is False
    # fora de DEMO confirmado: piso duro
    assert _payout_override_demo(_args(), list(feeds), feeds, **kw,
                                 **demo) is False
    # um candidato NO piso desliga o override (ha par que bate 1.75)
    feeds2 = dict(feeds, frxUSDJPY=_FeedP(Decimal('1.80')))
    assert _payout_override_demo(_args(perfil_demo_96=True),
                                 list(feeds2), feeds2, **kw,
                                 **demo) is False
    # sem candidatos: sem base para afrouxar
    assert _payout_override_demo(_args(perfil_demo_96=True), [], {},
                                 **kw, **demo) is False


async def _responder_payout(ws_holder, stop_flag, clock, payout):
    server = ServerProtocol(state=OPEN)
    consumed = 0
    while not stop_flag['stop']:
        ws = ws_holder.get('ws')
        if ws is None:
            await asyncio.sleep(0.005)
            continue
        while consumed < len(ws.transport.sent):
            server.receive_data(ws.transport.sent[consumed])
            consumed += 1
        for ev in server.events_received():
            if not isinstance(ev.data, (str, bytes)):
                continue
            req = json.loads(ev.data)
            rid = req.get('req_id')
            if 'balance' in req:
                reply = dict(req_id=rid, msg_type='balance', echo_req=req,
                             balance=dict(balance=10000, currency='USD'))
            elif 'proposal' in req:
                reply = dict(req_id=rid, msg_type='proposal', echo_req=req,
                             proposal=dict(id='p1', ask_price=1,
                                           payout=payout))
            elif 'buy' in req:
                reply = dict(req_id=rid, msg_type='buy', echo_req=req,
                             buy=dict(contract_id=804, buy_price=1))
            elif 'profit_table' in req:
                base = int(clock['t']) - 915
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


async def _roda(tmp_path, monkeypatch, capsys, payout, extra, max_min):
    monkeypatch.setattr(runner, '_feed_contexts', f._fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        f._make_role_inputs(clock))

    async def sleep(d):
        if d != 1:
            clock['t'] += max(d, .001)
        await asyncio.sleep(0)

    async def pump(feeds, sf):
        return None

    holder = {}
    flag = {'stop': False}
    responder = asyncio.create_task(
        _responder_payout(holder, flag, clock, payout))
    work = tmp_path / 'work'
    db = tmp_path / 'run.sqlite'
    try:
        code = await runner.run(
            session_factory=f._session_factory_with(holder),
            llm_factory=lambda a: f.FakeLlm(),
            calendar_factory=lambda: None,
            sleep=sleep, feed_pump=pump,
            monotonic=lambda: clock['t'],
            utc=lambda: clock['t'],
            now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=lambda: {s: f.FakeFeed() for s in runner.PAIRS},
            argv=['--aceite1-live-demo', '--service', 'svc',
                  '--username', 'usr', '--pin', 'DOT_TEST',
                  '--llm-service', 'lsvc', '--llm-username', 'lusr',
                  '--db-path', str(db), '--work-root', str(work),
                  '--max-minutes', str(max_min), *extra])
    finally:
        flag['stop'] = True
        responder.cancel()
    capsys.readouterr()
    linhas = [json.loads(l) for l in
              (work / 'cycle-log.jsonl').read_text().splitlines()]
    return code, linhas, work, db


@pytest.mark.asyncio
async def test_duas_bordas_payout_baixo_sem_recoleta(tmp_path, monkeypatch,
                                                     capsys):
    """registro: borda recusada por payout e DECISAO - duas bordas
    consecutivas com payout 1.69 geram UMA coleta por cycle_id, sem
    recoleta do mesmo par, e nenhuma ordem."""
    code, linhas, work, db = await _roda(tmp_path, monkeypatch, capsys,
                                         1.69, [], 3)
    coletas = [l for l in linhas if l.get('gate_reason') == 'collect_window']
    recusas = [l for l in linhas
               if l.get('gate_reason') == 'payout_below_min']
    # >= 2 bordas consecutivas, TODAS recusadas por payout...
    assert len(recusas) >= 2, linhas
    # ...e cada borda coletada UMA unica vez (sem a 2a coleta do DRY
    # 00:45): cycle_ids distintos e uma recusa por coleta.
    ids = [l['cycle_id'] for l in coletas]
    assert len(set(ids)) == len(ids), ids
    assert len(coletas) == len(recusas), (len(coletas), len(recusas))
    c = sqlite3.connect(db)
    assert c.execute('SELECT count(*) FROM orders').fetchone()[0] == 0
    c.close()


@pytest.mark.asyncio
async def test_perfil_demo_entra_abaixo_do_piso_marcado(tmp_path, monkeypatch,
                                                        capsys):
    """decisão registrada: perfil DEMO + todos os pares abaixo do piso =>
    entra no par operado MESMO ASSIM, marcado payout_abaixo_piso=sim
    no log e na memoria do par; dry para antes de qualquer BUY."""
    code, linhas, work, db = await _roda(
        tmp_path, monkeypatch, capsys, 1.69,
        ['--dry-dispatch', '--perfil-demo-96'], 5)
    marcadas = [l for l in linhas
                if l.get('payout_abaixo_piso') == 'sim']
    # Layout atual (v22x37a, fallback E-8/fila_borda): o DEMO-96 entra em
    # TODA borda da fila, um par por borda. Invariantes (decisão registrada 13:12:35):
    # (1) exatamente 1 marcada por par da fila, nunca mais;
    pares = sorted(runner.PAIRS)
    assert sorted(m['symbol'] for m in marcadas) == pares, marcadas
    # (2) cada uma aprovada e marcada pelo motivo payout_abaixo_piso;
    assert all(m['approved'] is True for m in marcadas), marcadas
    mem = sorted((work / 'pair-memory').glob('pair-*.jsonl'))
    assert mem, 'memoria do par nao gravada'
    eventos = [json.loads(l) for m in mem
               for l in m.read_text().splitlines()]
    assert any(e['kind'] == 'decision'
               and e['payload'].get('payout_abaixo_piso') is True
               for e in eventos), eventos
    # (3) dry: NENHUM frame BUY no transporte
    c = sqlite3.connect(db)
    assert c.execute('SELECT count(*) FROM orders').fetchone()[0] == 0
    c.close()
    # (4) caso negativo no mesmo teste (decisão registrada 13:12:35): perfil REAL
    # (sem --perfil-demo-96), mesmo payout 1.69 abaixo do piso =>
    # ZERO entradas (sem marcada, sem aprovado, sem ordem).
    real_dir = tmp_path / 'real'
    real_dir.mkdir()
    code2, linhas2, work2, db2 = await _roda(
        real_dir, monkeypatch, capsys, 1.69, ['--dry-dispatch'], 5)
    assert not [l for l in linhas2
                if l.get('payout_abaixo_piso') == 'sim'], linhas2
    assert not [l for l in linhas2 if l.get('approved') is True], linhas2
    c = sqlite3.connect(db2)
    assert c.execute('SELECT count(*) FROM orders').fetchone()[0] == 0
    c.close()
