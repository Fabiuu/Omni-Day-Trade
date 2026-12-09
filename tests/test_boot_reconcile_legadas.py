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
