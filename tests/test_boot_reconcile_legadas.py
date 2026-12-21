"""Boot-reconcile de linhas 'intent' pendentes (contract_id NULL).

Ordens do dono 14:24:37 + 14:58:07: no boot, uma linha legada ATIVA
(state 'intent', contract_id NULL — crash no meio do slot ou chave
':decision:' importada pela migracao 1.0.0->1.1.0 da #291) NAO pode
bloquear o par para sempre. O boot reconcilia com a leitura READ-ONLY da
Deriv (portfolio + profit_table) e so entao marca o desfecho, com motivo
e evidencia gravados na mesma transacao:
  (a) contrato liquidado (1 candidato vendido na janela) -> 'settled';
  (b) contrato nunca existiu (0 candidatos nas duas leituras) ->
      'resolved_no_buy' (abandonada);
  (c) saldo ja liquidado na Deriv DEMO -> a linha vira terminal e NUNCA
      reabre posicao (a reconciliacao nao tem caminho de buy);
qualquer outra forma (candidato aberto, mais de um candidato, envelope
invalido) = manual_review, a linha segue pendente (fail-closed).
Idempotente: rodar a reconciliacao duas vezes seguidas no boot da o
MESMO estado (segunda passada = 'noop', zero escrita)."""
import json
import sqlite3

import pytest

from engine.execution.executor import install_intent_schema
from engine.application.forex_demo_dispatch_ledger import (
    reconcilia_boot_intent_pendente)

DAY = 86_400_000
CREATED = DAY + 2000
OBSERVED = CREATED + 901_000  # > 15 min (prazo minimo da leitura)
KEY = 'dot-a:forex:frxEURUSD:decision:41'


@pytest.fixture
def conn(tmp_path):
    c = sqlite3.connect(tmp_path / 'intent.sqlite', isolation_level=None)
    install_intent_schema(c)
    yield c
    c.close()


def seed_legada(c, key=KEY, scope='eur', state='intent', created=CREATED):
    c.execute(
        'INSERT INTO order_intents(idempotency_key,scope,decision_id,'
        'proposal_id,ask_price,created_ms,state,settle_profit,'
        'settle_epoch,settle_digest,settle_status) '
        "VALUES(?,?,1,'p',?,?,?,NULL,NULL,NULL,NULL)",
        (key, scope, 1, created, state))


def _req(req_id):
    return dict(profit_table=1, date_from=CREATED // 1000 - 60, limit=500,
                offset=0, sort='DESC', req_id=req_id)


def profit_raw(rows, req_id=77):
    return json.dumps({'echo_req': _req(req_id), 'req_id': req_id,
                       'msg_type': 'profit_table',
                       'profit_table': {'count': len(rows),
                                        'transactions': rows}})


def portfolio_raw(rows, req_id=55):
    return json.dumps({'echo_req': dict(portfolio=1, req_id=req_id),
                       'req_id': req_id, 'msg_type': 'portfolio',
                       'portfolio': {'contracts': rows}})


VENDIDO = dict(contract_id=987654321, transaction_id=111,
               buy_price='1.00', sell_price='1.74',
               purchase_time=CREATED // 1000 + 2,
               sell_time=CREATED // 1000 + 902)


def reconcilia(c, key=KEY, pf_rows=(), pt_rows=()):
    return reconcilia_boot_intent_pendente(
        c, key=key, portfolio_raw=portfolio_raw(list(pf_rows)),
        profit_raw=profit_raw(list(pt_rows)), portfolio_request_id=55,
        profit_request_id=77, observed_ms=OBSERVED)


def linha(c, key=KEY):
    return c.execute(
        'SELECT scope,decision_id,proposal_id,ask_price,created_ms,state,'
        'contract_id,settle_profit,settle_status FROM order_intents'
        ' WHERE idempotency_key=?', (key,)).fetchone()


def test_boot_reconcile_legada_liquidada_marca_settled(conn):
    # Caso (a) do dono 14:24:37: linha legada ATIVA com contract_id NULL,
    # profit_table mostra o contrato do slot LIQUIDADO (1 candidato
    # vendido na janela) -> settled com o contract_id da prova, lucro e
    # motivo gravados; o par deixa de contar na exposure ativa.
    seed_legada(conn)
    out = reconcilia(conn, pt_rows=[VENDIDO])
    assert out['status'] == 'settled'
    assert out['motivo'] == 'boot_contrato_liquidado'
    scope, did, prop, ask, created, state, cid, profit, st = linha(conn)
    assert (state, cid) == ('settled', 987654321)
    assert (scope, did, prop, ask, created) == ('eur', 1, 'p', 1, CREATED)
    assert profit == '0.74' and st == 'won'
    ev = conn.execute(
        'SELECT motivo,evidence FROM boot_reconcile_evidence'
        ' WHERE idempotency_key=?', (KEY,)).fetchone()
    assert ev[0] == 'boot_contrato_liquidado'
    assert json.loads(ev[1])['contract_id'] == 987654321
    assert not conn.in_transaction


def test_boot_reconcile_legada_nunca_existiu_marca_abandonada(conn):
    # Caso (b): 0 candidatos nas DUAS leituras (mesma disciplina da
    # prova_sem_compra) -> resolved_no_buy (abandonada) com motivo
    # logado; a linha deixa de bloquear o par.
    seed_legada(conn)
    out = reconcilia(conn)
    assert out['status'] == 'resolved_no_buy'
    assert out['motivo'] == 'boot_sem_contrato_nas_duas_leituras'
    assert linha(conn)[5:7] == ('resolved_no_buy', None)
    assert conn.execute(
        "SELECT motivo FROM boot_reconcile_evidence"
        " WHERE idempotency_key=?", (KEY,)).fetchone()[0] == \
        'boot_sem_contrato_nas_duas_leituras'
    assert not conn.in_transaction


def test_boot_reconcile_saldo_liquidado_nao_reabre_posicao(conn):
    # Caso (c) do dono 14:47:30/14:58:07: contract_id NULL com o saldo
    # ja liquidado na Deriv DEMO -> a reconciliacao marca o desfecho
    # terminal e NUNCA reabre posicao: sem buy, sem retry, e o slot
    # resolvido nao volta a contar como ativo.
    seed_legada(conn)
    out = reconcilia(conn, pt_rows=[VENDIDO])
    assert out['status'] == 'settled'
    assert out.get('retry_buy') is False
    assert out.get('buy') is None
    assert linha(conn)[5] == 'settled'
    # Segunda decision NO MESMO slot legado nao e criada nem disparada:
    # a funcao nao tem caminho de compra e a linha segue terminal.
    assert conn.execute(
        "SELECT count(*) FROM order_intents WHERE state='intent'"
        ).fetchone()[0] == 0
    assert not conn.in_transaction


def test_boot_reconcile_idempotente_mesmo_estado_duas_passadas(conn):
    # Dono 14:58:07: rodar a reconciliacao DUAS vezes seguidas no boot
    # da o MESMO estado — a segunda passada e 'noop' com ZERO escrita
    # (mesma linha, mesma evidencia, mesma contagem).
    seed_legada(conn)
    out1 = reconcilia(conn, pt_rows=[VENDIDO])
    assert out1['status'] == 'settled'
    antes = conn.execute('SELECT * FROM order_intents').fetchall()
    ev_antes = conn.execute(
        'SELECT * FROM boot_reconcile_evidence').fetchall()
    out2 = reconcilia(conn, pt_rows=[VENDIDO])
    assert out2['status'] == 'noop'
    assert conn.execute('SELECT * FROM order_intents').fetchall() == antes
    assert conn.execute(
        'SELECT * FROM boot_reconcile_evidence').fetchall() == ev_antes
    assert not conn.in_transaction


def test_boot_reconcile_candidato_aberto_ou_ambiguo_manual_review(conn):
    # Fail-closed: candidato ABERTO no portfolio (nao liquidado) ou
    # MAIS DE UM candidato na janela = manual_review, a linha segue
    # 'intent' pendente (nunca adivinhar por janela).
    seed_legada(conn)
    aberto = dict(contract_id=987654322,
                  purchase_time=CREATED // 1000 + 2)
    out = reconcilia(conn, pf_rows=[aberto])
    assert out['status'] == 'manual_review'
    assert linha(conn)[5:7] == ('intent', None)
    out2 = reconcilia(conn, pt_rows=[VENDIDO, dict(
        VENDIDO, contract_id=987654323, transaction_id=112)])
    assert out2['status'] == 'manual_review'
    assert linha(conn)[5:7] == ('intent', None)
    assert conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table'"
        " AND name='boot_reconcile_evidence'").fetchone()[0] == 0
    assert not conn.in_transaction


class _SessaoFake:
    """Sessao read-only minima: portfolio + profit_table na ordem."""

    def __init__(self, pf, pt):
        self._pf = pf
        self._pt = pt
        self.chamadas = []

    async def _portfolio_message(self):
        self.chamadas.append('portfolio')
        return self._pf, 55

    async def _profit_table_message(self, date_from=0):
        self.chamadas.append('profit_table')
        return self._pt, 77


def test_gancho_runner_reconcilia_no_boot(conn):
    # Gancho do runner (ordem do dono 14:24:37): UMA passada no startup,
    # leituras READ-ONLY da sessao, desfecho gravado pela reconciliacao.
    import asyncio
    from scripts.aceite_1_live_demo import _reconcilia_boot_intents_pendentes
    seed_legada(conn)
    sess = _SessaoFake(portfolio_raw([]), profit_raw([VENDIDO]))
    out = asyncio.run(_reconcilia_boot_intents_pendentes(
        conn=conn, session=sess, now_ms=lambda: OBSERVED))
    assert out == [dict(key=KEY, result='settled',
                        motivo='boot_contrato_liquidado')]
    assert sess.chamadas == ['portfolio', 'profit_table']
    assert linha(conn)[5:7] == ('settled', 987654321)
    # Idempotente no boot: segunda passada nao le nem escreve nada.
    sess2 = _SessaoFake(portfolio_raw([]), profit_raw([VENDIDO]))
    out2 = asyncio.run(_reconcilia_boot_intents_pendentes(
        conn=conn, session=sess2, now_ms=lambda: OBSERVED))
    assert out2 == []
    assert sess2.chamadas == []
    assert not conn.in_transaction


def test_gancho_runner_falha_na_leitura_nao_toca(conn):
    # Falha de transporte = manual_review daquela linha, ZERO escrita,
    # nunca levanta (o boot segue; o par fica bloqueado pela exposure).
    import asyncio
    from scripts.aceite_1_live_demo import _reconcilia_boot_intents_pendentes

    class _SessaoQuebra:
        async def _portfolio_message(self):
            raise ConnectionError('caiu')

        async def _profit_table_message(self, date_from=0):
            raise ConnectionError('caiu')

    seed_legada(conn)
    out = asyncio.run(_reconcilia_boot_intents_pendentes(
        conn=conn, session=_SessaoQuebra(), now_ms=lambda: OBSERVED))
    assert out == [dict(key=KEY, result='manual_review',
                        motivo='falha_na_reconciliacao')]
    assert linha(conn)[5:7] == ('intent', None)
    assert not conn.in_transaction


def test_boot_chama_o_gancho_de_reconciliacao():
    # Guarda estrutural: o startup do runner chama o gancho DEPOIS da
    # reconciliacao dos unknowns (mesma regiao do boot, conta DEMO).
    import ast
    import inspect
    import scripts.aceite_1_live_demo as runner
    arvore = ast.parse(inspect.getsource(runner))
    fonte = inspect.getsource(runner)
    assert fonte.count('_reconcilia_boot_intents_pendentes') >= 2, (
        'definicao e chamada do gancho ausentes no runner')
    pos_def = fonte.index('async def _reconcilia_boot_intents_pendentes')
    pos_chamada = fonte.index(
        'await _reconcilia_boot_intents_pendentes(', pos_def)
    pos_unknown = fonte.index('_reconcilia_unknowns_startup(',
                             fonte.index('ODT_RECONCILIA_UNKNOWN (decisão'))
    assert pos_chamada > pos_unknown
    assert arvore is not None


def test_resumo_do_boot_vai_pro_cycle_log(conn):
    # Ordem do dono 15:07:50: o gancho loga o RESUMO do boot
    # (settled/abandonada/manual_review) — o painel consome o cycle-log
    # (web/ e da Muse; campo 'boot_reconcile' entrou no allowlist do
    # log_cycle no mesmo commit).
    import asyncio
    from scripts.aceite_1_live_demo import _reconcilia_boot_intents_pendentes
    registros = []

    def fake_log(**fields):
        registros.append(fields)

    seed_legada(conn)
    seed_legada(conn, key='dot-a:forex:frxGBPUSD:decision:42', scope='gbp')
    sess = _SessaoFake(portfolio_raw([]), profit_raw([VENDIDO]))
    out = asyncio.run(_reconcilia_boot_intents_pendentes(
        conn=conn, session=sess, now_ms=lambda: OBSERVED,
        log_cycle=fake_log))
    assert len(out) == 2
    resumo = [r for r in registros
              if r.get('gate_reason') == 'boot_reconcile_resumo']
    assert len(resumo) == 1
    assert resumo[0]['boot_reconcile'] == {
        'settled': 2, 'abandonada': 0, 'manual_review': 0}


def test_manual_review_bloqueia_so_o_par_ambiguo(tmp_path):
    # Ordem do dono 15:07:50: manual_review bloqueia SO o contrato
    # ambiguo, NAO o motor inteiro — os outros pares seguem reservando.
    from engine.risk.forex_control import install_control
    from engine.risk.forex_streak import install_streak
    from test_forex_session_net_risk import risk
    from test_forex_intent_exposure import PAIRS
    c = sqlite3.connect(tmp_path / 'intent.sqlite', isolation_level=None)
    try:
        install_intent_schema(c)
        install_control(c, 's', DAY + 1000)
        install_streak(c, 's')
        # Linha legada do GBP ambigua (2 candidatos) -> manual_review,
        # segue 'intent' pendente.
        seed_legada(c, key='dot-a:forex:frxGBPUSD:decision:42',
                    scope='gbp')
        out = reconcilia_boot_intent_pendente(
            c, key='dot-a:forex:frxGBPUSD:decision:42',
            portfolio_raw=portfolio_raw([]),
            profit_raw=profit_raw([VENDIDO,
                                   dict(VENDIDO, contract_id=987654323,
                                        transaction_id=112)]),
            portfolio_request_id=55, profit_request_id=77,
            observed_ms=OBSERVED)
        assert out['status'] == 'manual_review'
        # EUR livre: a reserva passa (o motor nao para).
        k = risk().reserve_forex_intent(
            c, pair_scopes=PAIRS, session_start_ms=DAY + 1000,
            day_start_ms=DAY, symbol='frxEURUSD', decision_id=1,
            proposal_id='p', created_ms=DAY + 2000,
            control_session_id='s')
        assert k == 'eur:slot:87300:dec:1'
        # GBP segue bloqueado SO pela linha ambigua pendente.
        import pytest as _pt
        with _pt.raises(ValueError, match='active_pair'):
            risk().reserve_forex_intent(
                c, pair_scopes=PAIRS, session_start_ms=DAY + 1000,
                day_start_ms=DAY, symbol='frxGBPUSD', decision_id=2,
                proposal_id='p', created_ms=DAY + 2000,
                control_session_id='s')
        assert not c.in_transaction
    finally:
        c.close()
