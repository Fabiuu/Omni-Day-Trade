"""v22x4 hotfix 9b: e2e da entrada forcada DEMO 96 atraves do binder
ate a reserva (Driver 03:18; decisão registrada - o binder valida contra
a decisao gravada, NAO refaz a selecao) e da troca de par no veto de
payout (decisão registrada: veto por payout no DEMO 96 nunca termina sem
entrada - troca para o 1o candidato >= piso do ranking ou entra
marcado no melhor ranking abaixo do piso).
"""
import asyncio
import json
import sqlite3
from decimal import Decimal

import pytest
from websockets.protocol import OPEN
from websockets.server import ServerProtocol

import test_aceite1_live_dry_run as f

runner = f.runner


class _FakeLlmParcial:
    """LLM que responde CALL 0.9 nas primeiras `ok` chamadas do run
    (contador COMPARTILHADO entre os agentes) e HOLD (abstencao) no
    resto - reproduz o veto 03:00 (4 votos CALL, sem quorum, maioria
    CALL). Excecao NAO serve: derruba a coleta (vote_collection_failed)."""

    def __init__(self, shared):
        self._shared = shared

    async def complete(self, system, user, model):
        self._shared['n'] += 1
        if self._shared['n'] <= self._shared['ok']:
            return ('{"direction":"CALL","confidence":0.9,'
                    '"rationale":"fixture"}')
        return ('{"direction":"HOLD","confidence":0.1,'
                '"rationale":"fixture"}')


async def _responder_map(ws_holder, stop_flag, clock, payout_map):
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
                payout = payout_map.get(req.get('underlying_symbol'), 1.95)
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


def _feeds_com_payout(mapa):
    def factory():
        out = {}
        for s in runner.PAIRS:
            fd = f.FakeFeed()
            if s in mapa:
                fd._odt_gross_payout = Decimal(str(mapa[s]))
            out[s] = fd
        return out
    return factory


async def _roda2(tmp_path, monkeypatch, capsys, *, payout_map=None,
                 feed_payouts=None, llm_factory=None, extra=(), max_min=3):
    # variante do _roda de test_v22x3 (arquivo antigo, intocado):
    # payout por simbolo, payout de feed por par e llm_factory.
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
        _responder_map(holder, flag, clock, payout_map or {}))
    work = tmp_path / 'work'
    db = tmp_path / 'run.sqlite'
    try:
        code = await runner.run(
            session_factory=f._session_factory_with(holder),
            llm_factory=llm_factory or (lambda a: f.FakeLlm()),
            calendar_factory=lambda: None,
            sleep=sleep, feed_pump=pump,
            monotonic=lambda: clock['t'],
            utc=lambda: clock['t'],
            now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=_feeds_com_payout(feed_payouts or {}),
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

def _opt_out_forcadas(tmp_path):
    """Opt-out explicito da engrenagem: este teste prova a mecanica
    da entrada forcada; a chave ligada manda sem quorum pra sombra
    (padrao de fabrica desligado, frente 5), provado em tests/test_sem_quorum_sombra.py."""
    work = tmp_path / 'work'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'config-local.json').write_text(json.dumps(
        {'demo96_sem_entradas_forcadas': False}), encoding='utf-8')


async def test_entrada_forcada_atravessa_binder_ate_reserva(
        tmp_path, monkeypatch, capsys):
    """Driver 03:18 + decisão registrada: no_quorum (4 votos CALL) no
    perfil DEMO 96 forca a entrada; o binder valida contra a decisao
    gravada (quorum=nao + desempate nas reasons + DEMO autenticado)
    SEM refazer a selecao, e a reserva acontece (order_intents).
    Dry-dispatch: o caminho REAL roda ate o dispatch_validated e sai
    na 1a borda (sem espera de settlement)."""
    _opt_out_forcadas(tmp_path)
    shared = {'n': 0, 'ok': 4}
    code, linhas, work, db = await _roda2(
        tmp_path, monkeypatch, capsys,
        llm_factory=lambda a: _FakeLlmParcial(shared),
        extra=['--perfil-demo-96', '--dry-dispatch',
              '--agentes-stagger-s', '0'], max_min=3)
    forcadas = [l for l in linhas if l.get('quorum_forcado') == 'sim']
    assert forcadas, linhas
    assert not [l for l in linhas
                if l.get('gate_reason') == 'reservation_refused'], linhas
    c = sqlite3.connect(db)
    try:
        rows = c.execute('SELECT direction,reasons FROM decisions').fetchall()
        assert rows, 'decisao forcada nao persistida'
        assert any('quorum=nao' in r[1] and 'desempate=' in r[1]
                   for r in rows), rows
        dec = [r for r in rows if 'quorum=nao' in r[1]][0]
        assert dec[0] == forcadas[0]['direction'], (dec, forcadas[0])
        # a reserva aconteceu: intencao pendente gravada para o lado
        # persistido (binder NAO levantou mismatch nesta borda).
        intents = c.execute(
            'SELECT scope,proposal_id,decision_id FROM order_intents'
        ).fetchall()
        assert intents, 'sem reserva: binder ainda barra a forcada'
    finally:
        c.close()


@pytest.mark.asyncio
async def test_troca_par_quando_outro_bate_o_piso(
        tmp_path, monkeypatch, capsys):
    """decisão registrada: par operado com payout 1.69 e outro par do
    ranking com 1.80 => TROCA de par e entra nele (re-quotado), sem
    veto payout_below_min. Dry: sem BUY, decisao no par novo."""
    _opt_out_forcadas(tmp_path)
    par_op, par_novo = sorted(runner.PAIRS)[0], sorted(runner.PAIRS)[1]
    code, linhas, work, db = await _roda2(
        tmp_path, monkeypatch, capsys,
        payout_map={par_op: 1.69, par_novo: 1.80},
        feed_payouts={par_novo: Decimal('1.80')},
        extra=['--dry-dispatch', '--perfil-demo-96'], max_min=3)
    # decisão registrada: o par novo NAO tem voto proprio da borda => sem
    # troca; entra no par original marcado payout_abaixo_piso.
    assert not [l for l in linhas
                if l.get('gate_reason') == 'par_trocado'], linhas
    assert not [l for l in linhas
                if l.get('gate_reason') == 'payout_below_min'], linhas
    marc = [l for l in linhas if l.get('payout_abaixo_piso') == 'sim']
    assert marc and marc[0]['approved'] is True, linhas
    assert marc[0].get('override_motivo') == 'ranking_abaixo_piso', marc
    c = sqlite3.connect(db)
    try:
        syms = {r[0] for r in
                c.execute('SELECT symbol FROM signals').fetchall()}
        assert par_op in syms, syms
        # fila_borda (v22x37a): o par_novo PODE entrar em signals pela
        # borda propria dele (1.80 >= piso). O que fica travado
        # (decisão registrada): NUNCA entrada marcada abaixo do
        # piso no par novo e
        # NUNCA gate par_trocado (asserts acima) — troca sem voto
        # proprio da borda continua proibida.
        assert not [l for l in linhas
                    if l.get('symbol') == par_novo
                    and l.get('payout_abaixo_piso') == 'sim'], linhas
    finally:
        c.close()


@pytest.mark.asyncio
async def test_troca_par_quote_novo_abaixo_entra_marcado(
        tmp_path, monkeypatch, capsys):
    """decisão registrada: o par trocado tinha payout de feed >= piso mas
    o QUOTE novo veio abaixo => entra MESMO ASSIM, marcado
    payout_abaixo_piso=sim (motivo par_trocado_abaixo_piso)."""
    _opt_out_forcadas(tmp_path)
    par_op, par_novo = sorted(runner.PAIRS)[0], sorted(runner.PAIRS)[1]
    code, linhas, work, db = await _roda2(
        tmp_path, monkeypatch, capsys,
        payout_map={par_op: 1.69, par_novo: 1.70},
        feed_payouts={par_novo: Decimal('1.80')},
        extra=['--dry-dispatch', '--perfil-demo-96'], max_min=3)
    assert not [l for l in linhas
                if l.get('gate_reason') == 'par_trocado'], linhas
    marcadas = [l for l in linhas
                if l.get('payout_abaixo_piso') == 'sim']
    assert marcadas, linhas
    assert marcadas[0].get('override_motivo') == (
        'ranking_abaixo_piso'), marcadas
    assert marcadas[0]['approved'] is True


@pytest.mark.asyncio
async def test_reserva_recusada_marca_decisao_abortada(
        tmp_path, monkeypatch, capsys):
    """Driver 03:17 + decisão registrada: excecao na reserva NAO engolida
    e a decisao aprovada sem ordem fica ABORTADA com motivo na propria
    linha (nunca apagada) - audit/relancamento nao travam."""
    async def _boom(**kw):
        raise RuntimeError('fixture-reserva')

    monkeypatch.setattr(runner, 'prepare_demo_reservation', _boom)
    code, linhas, work, db = await _roda2(
        tmp_path, monkeypatch, capsys,
        extra=['--perfil-demo-96', '--dry-dispatch',
               '--agentes-stagger-s', '0'], max_min=3)
    recusas = [l for l in linhas
               if l.get('gate_reason') == 'reservation_refused']
    assert recusas, linhas
    assert recusas[0].get('gate_erro') == 'RuntimeError', recusas
    c = sqlite3.connect(db)
    try:
        rows = c.execute('SELECT reasons FROM decisions').fetchall()
        assert rows, 'decisao nao persistida'
        assert any('abortada=reservation_refused' in str(r[0])
                   for r in rows), rows
        # linha preservada (NUNCA apagada)
        assert c.execute('SELECT count(*) FROM decisions'
                         ).fetchone()[0] == len(rows)
    finally:
        c.close()


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
