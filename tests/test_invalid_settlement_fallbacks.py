import logging

from test_invalid_settlement_cura import conn, _seed  # noqa: F401


def _run(conn, caplog, *, now=1700000000):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements

    caplog.set_level(logging.DEBUG, logger='engine.application.forex_settlement_heal')
    result = None
    for _ in range(4):
        result = heal_incomplete_settlements(
            conn, fetch_contract=lambda cid: None, log_cycle=lambda **kw: None,
            ja_logados=set(), max_falhas=1, now_s=now)
        if result['sem_prova'] or result['sem_preco']:
            break
    return result


def _check_log(caplog, fonte, classe, ruim):
    records = [r for r in caplog.records if 'invalid_settlement_heal_fallback' in r.getMessage()]
    assert any(f'fonte={fonte}' in r.getMessage() and classe in r.getMessage() for r in records), (
        f'fonte={fonte}, classe={classe}, registros={[r.getMessage() for r in records]!r}')
    assert all(ruim not in r.getMessage() for r in caplog.records), (
        f'valor sensivel {ruim!r} apareceu nos logs: {[r.getMessage() for r in caplog.records]!r}')


def test_epoch_open_fallback_logged_and_created_ms_remains_pending(conn, caplog):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'epoch-key', 'settled', 1700000000000, contract_id=555)
    conn.execute('UPDATE order_intents SET order_id=999 WHERE contract_id=555')
    conn.execute('DROP TABLE orders')
    caplog.set_level(logging.DEBUG, logger='engine.application.forex_settlement_heal')
    result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: {'contract_id':cid,'status':'open','is_sold':0,'profit':0}, log_cycle=lambda **kw: None, ja_logados=set(), now_s=1700001000)
    _check_log(caplog, 'epoch_open', 'OperationalError', 'no such table')
    assert result['pendentes'] == [555], f'resultado real: {result!r}'


def test_buy_price_fallback_logged_then_contract_stake_used(conn, caplog):
    _seed(conn, 'buy-key', 'settled', 2000, contract_id=555, ask='7.25')
    conn.execute("INSERT INTO orders(id,decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(7,1,555,'ruim-buy',1,900,'open')")
    conn.execute('UPDATE order_intents SET order_id=7 WHERE contract_id=555')
    conn.execute("INSERT INTO contract_stake(contract_id,stake) VALUES(555,'3.5')")
    result = _run(conn, caplog)
    _check_log(caplog, 'buy_price', 'InvalidOperation', 'ruim-buy')
    real = conn.execute('SELECT settle_profit FROM order_intents WHERE contract_id=555').fetchone()[0]
    assert result['sem_prova'] == [555] and real == '-3.5', f'resultado={result!r}, preco real={real!r}'


def test_contract_stake_fallback_logged_then_ask_used(conn, caplog):
    _seed(conn, 'stake-key', 'settled', 2000, contract_id=555, ask='7.25')
    conn.execute("INSERT INTO orders(id,decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(7,1,555,'ruim-buy',1,900,'open')")
    conn.execute('UPDATE order_intents SET order_id=7 WHERE contract_id=555')
    conn.execute('DROP TABLE contract_stake')
    conn.execute('CREATE TABLE contract_stake(contract_id INTEGER PRIMARY KEY, wrong TEXT)')
    conn.execute("INSERT INTO contract_stake VALUES(555,'secret-stake')")
    result = _run(conn, caplog)
    _check_log(caplog, 'contract_stake', 'OperationalError', 'secret-stake')
    real = conn.execute('SELECT settle_profit FROM order_intents WHERE contract_id=555').fetchone()[0]
    assert result['sem_prova'] == [555] and real == '-7.25', f'resultado={result!r}, preco real={real!r}'


def test_ask_price_fallback_logged_then_sem_preco(conn, caplog):
    _seed(conn, 'ask-key', 'settled', 2000, contract_id=555, ask='ruim-ask')
    conn.execute("UPDATE order_intents SET ask_price='ruim-ask' WHERE contract_id=555")
    result = _run(conn, caplog)
    _check_log(caplog, 'ask_price', 'InvalidOperation', 'ruim-ask')
    assert result['sem_preco'] == [555] and result['pendentes'] == [555], f'resultado real: {result!r}'
