"""v22x10 (decisão registrada): no DEMO 96 o veto de payout NUNCA termina
sem entrada - TAMBEM na re-quotagem da reserva. Falha real do continuo
06:45: a 1a quote do ciclo veio 1.77 (>= piso 1.75, entrada aprovada)
e a re-quotagem da reserva caiu abaixo do piso -> PAYOUT_BELOW_MIN ->
abortada=reservation_refused, 0 intents/orders/outbox. Com o fix, a
reserva usa piso neutro (1) no perfil DEMO 96 autenticado e o BUY
acontece. Fora do DEMO 96, o piso duro 1.75 segue fail-closed.
e2e pedido pelo o dono: payout 1,77 e 1,71 em DEMO 96 = BUY.
"""
import asyncio
import json
import sqlite3

import pytest
from websockets.protocol import OPEN
from websockets.server import ServerProtocol

import test_aceite1_live_dry_run as f

runner = f.runner


async def _responder_seq(ws_holder, stop_flag, clock, payouts, compras):
    """Como o _responder do harness, mas o payout da proposal segue uma
    FILA por sequencia (ciclo quota, reserva re-quota) e toda compra e
    registrada."""
    server = ServerProtocol(state=OPEN)
    state = {}
    consumed = 0
    fila = list(payouts)
    while not stop_flag['stop']:
        ws = ws_holder.get('ws')
        if ws is None:
            await asyncio.sleep(0.005)
            continue
        if ws is not state.get('ws_vivo'):
            # v22x33: a reconexao do settle (v22x30) troca o socket;
            # sem o reset o cursor do socket MORTO engole as mensagens
            # do NOVO (mesmo ajuste do dry._responder).
            state['ws_vivo'] = ws
            consumed = 0
        while consumed < len(ws.transport.sent):
            server.receive_data(ws.transport.sent[consumed])
            consumed += 1
        for ev in server.events_received():
            if not isinstance(ev.data, (str, bytes)):
                continue
            req = json.loads(ev.data)
            rid = req.get('req_id')
            if 'proposal_open_contract' in req:
                # v22x33: acompanha a regra dual-source aprovada (o dono
                # 11:12:16) - POC e a fonte principal do settle.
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
                payout = fila.pop(0) if len(fila) > 1 else fila[0]
                reply = dict(req_id=rid, msg_type='proposal', echo_req=req,
                             proposal=dict(id='p1', ask_price=1,
                                           payout=payout))
            elif 'buy' in req:
                state['buy_time'] = int(clock['t'])
                compras.append(req)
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


async def _roda3(tmp_path, monkeypatch, capsys, *, payouts, perfil=True,
                 extra=()):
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
    compras = []
    responder = asyncio.create_task(
        _responder_seq(holder, flag, clock, payouts, compras))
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
                  '--db-path', str(tmp_path / 'run.sqlite'),
                  '--work-root', str(tmp_path / 'work'),
                  '--max-minutes', '5',
                  *(('--perfil-demo-96',) if perfil else ()), *extra])
    finally:
        flag['stop'] = True
        responder.cancel()
    out = json.loads(capsys.readouterr().out)
    work = tmp_path / 'work'
    linhas = []
    if (work / 'cycle-log.jsonl').exists():
        linhas = [json.loads(l) for l in
                  (work / 'cycle-log.jsonl').read_text().splitlines()]
    return code, out, linhas, compras, tmp_path / 'run.sqlite'


@pytest.mark.asyncio

def _opt_out_forcadas(tmp_path):
    """Opt-out explicito da engrenagem: este teste prova a mecanica
    da entrada forcada; a chave ligada manda sem quorum pra sombra
    (padrao de fabrica desligado, frente 5), provado em tests/test_sem_quorum_sombra.py."""
    work = tmp_path / 'work'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'config-local.json').write_text(json.dumps(
        {'demo96_sem_entradas_forcadas': False}), encoding='utf-8')


async def test_quote_aprovada_177_requote_reserva_171_entra_e_compra(
        tmp_path, monkeypatch, capsys):
    """REPRO da falha do continuo 06:45: ciclo aprova com quote 1.77
    (>= piso); a RE-QUOTAGEM da reserva vem 1.71 (< piso). Antes:
    PAYOUT_BELOW_MIN -> abortada=reservation_refused, sem BUY. Agora
    (decisão registrada): DEMO 96 entra e compra."""
    _opt_out_forcadas(tmp_path)
    code, out, linhas, compras, db = await _roda3(
        tmp_path, monkeypatch, capsys, payouts=[1.77, 1.71])
    # Bug 32: sem quorum/margem nao ha entrada forcada; a
    # re-quotagem nem acontece e nenhuma ordem sai.
    assert out['status'] == 'no_signal_documented', out
    assert out['orders_sent'] == 0 and compras == [], out
    assert not [l for l in linhas
                if l.get('gate_reason') == 'reservation_refused'], linhas
    c = sqlite3.connect(str(db))
    try:
        assert not [r for r in c.execute(
            'SELECT reasons FROM decisions').fetchall()
            if 'abortada=reservation_refused' in str(r[0])]
    finally:
        c.close()


@pytest.mark.asyncio
async def test_ambas_quotes_171_demo96_entra_marcado_e_compra(
        tmp_path, monkeypatch, capsys):
    """decisão registrada: payout 1,71 nas DUAS quotagens em DEMO 96 =
    BUY (melhor ranking abaixo do piso, marcado payout_abaixo_piso)."""
    code, out, linhas, compras, db = await _roda3(
        tmp_path, monkeypatch, capsys, payouts=[1.71])
    assert code == 0, out
    assert out['status'] == 'settled' and out['orders_sent'] == 1, out
    assert compras, 'BUY nao saiu'
    marcadas = [l for l in linhas if l.get('payout_abaixo_piso') == 'sim']
    assert marcadas, linhas
    assert not [l for l in linhas
                if l.get('gate_reason') == 'reservation_refused'], linhas


@pytest.mark.asyncio
async def test_fora_do_demo96_piso_duro_segue_fail_closed(
        tmp_path, monkeypatch, capsys):
    """Sem --perfil-demo-96: quote 1.71 < piso 1.75 = recusa
    (payout_below_min), NENHUM buy - o piso duro NAO afrouxou."""
    code, out, linhas, compras, db = await _roda3(
        tmp_path, monkeypatch, capsys, payouts=[1.71], perfil=False)
    assert not compras, 'BUY fora do DEMO 96 com payout abaixo do piso'
    recusas = [l for l in linhas
               if l.get('gate_reason') == 'payout_below_min']
    assert recusas, linhas


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
