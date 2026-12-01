# v22x35.1 (Driver 21:48): saldo do painel ficava no valor pos-BUY ate
# a proxima compra. Agora o launcher soma o sell_price dos settles
# posteriores ao ultimo buy (credito real da conta DEMO).
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from scripts import launcher_demo_continuo as L
from engine.application.forex_demo_terminal import DDL as OUTBOX_DDL

SCHEMA = Path('engine/storage/schema.sql')
SCHEMA_INTENTS = Path('engine/storage/schema_intents.sql')


def _setup(tmp_path):
    ev = tmp_path / 'evidence'
    ev.mkdir()
    (ev / 'evidence-1.json').write_text(json.dumps({'receipt': {'buy': {
        'contract_id': 555, 'purchase_time': 1000,
        'balance_after': 9985.71}}}), encoding='utf-8')
    db = tmp_path / 'run.sqlite'
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA.read_text(encoding='utf-8'))
    conn.executescript(SCHEMA_INTENTS.read_text(encoding='utf-8'))
    conn.execute(OUTBOX_DDL)
    return db, conn


def _settle(conn, chave, epoch, sell_price, cid=900):
    conn.execute(
        "INSERT INTO order_intents (idempotency_key, scope, decision_id,"
        " proposal_id, ask_price, created_ms, state, settle_profit,"
        " settle_epoch) VALUES (?,?,?,?,?,?,'settled',?,?)",
        (chave, 'op:demo', 1, 'p-' + chave, 1.0, epoch * 1000,
         '0.70', epoch))
    payload = json.dumps({'settlement': {'sell_price': str(sell_price),
                                         'buy_price': '1.00',
                                         'profit': '0.70'}})
    conn.execute(
        "INSERT INTO forex_demo_terminal_outbox (intent_key,"
        " contract_id, settlement_digest, payload) VALUES (?,?,?,?)",
        (chave, cid, 'd-' + chave, payload))


def _cfg(tmp_path, db):
    return SimpleNamespace(work_root=tmp_path, db_path=db,
                           symbols=['frxEURUSD'])


def test_saldo_soma_settle_posterior_ao_ultimo_buy(tmp_path):
    db, conn = _setup(tmp_path)
    _settle(conn, 'w1', 2000, 1.70, cid=901)   # settle DEPOIS do buy: credita
    _settle(conn, 'w0', 500, 9.99, cid=902)    # settle ANTES do buy: ja no recibo
    conn.commit()
    conn.close()
    payload = L._montar_state_payload(_cfg(tmp_path, db),
                                      agora=lambda: 3000)
    assert payload['saldo_demo'] == 9987.41


def test_saldo_sem_settle_posterior_permanece_do_recibo(tmp_path):
    db, conn = _setup(tmp_path)
    _settle(conn, 'w0', 500, 9.99, cid=902)
    conn.commit()
    conn.close()
    payload = L._montar_state_payload(_cfg(tmp_path, db),
                                      agora=lambda: 3000)
    assert payload['saldo_demo'] == 9985.71


def test_saldo_sem_recibo_continua_sem_dado(tmp_path):
    db, conn = _setup(tmp_path)
    (tmp_path / 'evidence' / 'evidence-1.json').unlink()
    _settle(conn, 'w1', 2000, 1.70, cid=901)
    conn.commit()
    conn.close()
    payload = L._montar_state_payload(_cfg(tmp_path, db),
                                      agora=lambda: 3000)
    assert payload['saldo_demo'] is None
