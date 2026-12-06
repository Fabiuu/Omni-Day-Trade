import re

from tests.helpers.db_real import conn, _checar_colunas, _RAIZ  # noqa: F401


def _fonte_ledger():
    return (_RAIZ / 'engine/application/forex_demo_dispatch_ledger.py').read_text()


def test_trava_colunas_ledger(conn):
    fonte = _fonte_ledger()
    ddl_unknown = re.findall(
        r"CREATE TABLE IF NOT EXISTS unknown_resolution_evidence\([^']*\)", fonte
    )
    assert ddl_unknown, 'DDL unknown_resolution_evidence nao encontrado'
    conn.execute(ddl_unknown[0])

    fonte_streak = (_RAIZ / 'engine/risk/forex_streak.py').read_text()
    ddl_streak = re.findall(
        r"CREATE TABLE IF NOT EXISTS forex_streak_events\([^']*\)", fonte_streak
    )
    assert ddl_streak, 'DDL forex_streak_events nao encontrado'
    conn.execute(ddl_streak[0])

    achadas, faltantes = _checar_colunas(fonte, conn)
    tabelas = {item for item in achadas if isinstance(item, str)}
    assert {'order_intents', 'contract_stake', 'unknown_resolution_evidence', 'forex_streak_events'} <= tabelas, f'tabelas inspecionadas: {tabelas!r}'
    assert faltantes == [], f'colunas ausentes: {faltantes!r}'


def test_trava_colunas_ledger_ddl_contract_stake_igual_a_producao(conn):
    fonte = _fonte_ledger()
    match_fonte = re.search(r"CREATE TABLE IF NOT EXISTS contract_stake\([^']*\)", fonte)
    assert match_fonte, 'DDL contract_stake nao encontrado no ledger'
    ddl_producao = match_fonte.group(0).replace('IF NOT EXISTS ', '')

    fonte_fixture = (_RAIZ / 'tests/helpers/db_real.py').read_text()
    match_fixture = re.search(r"contract_stake\(contract_id INTEGER PRIMARY KEY,stake TEXT NOT NULL\)", fonte_fixture)
    assert match_fixture, 'DDL contract_stake nao encontrado na fixture'

    assert ddl_producao == 'CREATE ' + 'TABLE ' + match_fixture.group(0), f'divergencia de DDL: {ddl_producao!r}'


def test_trava_colunas_reserva(conn):
    fonte = (_RAIZ / 'engine/application/forex_demo_reservation.py').read_text()
    achadas, faltantes = _checar_colunas(fonte, conn)
    tabelas = {item for item in achadas if isinstance(item, str)}
    assert {'decisions'} <= tabelas, f'tabelas inspecionadas: {tabelas!r}'
    assert ('decisions', 'stake') in achadas, f'coluna decisions.stake ausente: {achadas!r}'
    assert ('decisions', 'id') in achadas, f'coluna decisions.id ausente: {achadas!r}'
    assert faltantes == [], f'colunas ausentes: {faltantes!r}'


def test_trava_colunas_ledger_reprova_fonte_mutada(conn):
    fonte = _fonte_ledger()
    mutada = fonte.replace('FROM contract_stake WHERE contract_id=?', 'FROM contract_stake WHERE cid=?', 1)
    assert mutada != fonte, 'fonte nao foi mutada'
    _, faltantes = _checar_colunas(mutada, conn)
    assert ('contract_stake', 'cid') in faltantes, f'checagem nao detectou coluna mutada; faltantes: {faltantes!r}'


def test_trava_colunas_ledger_reprova_coluna_de_order_intents(conn):
    fonte = _fonte_ledger()
    match = re.search(
        r"SELECT\s+scope,decision_id,proposal_id,ask_price,created_ms,state,contract_id,order_id\s+FROM\s+order_intents",
        fonte,
    )
    assert match, 'consulta de order_intents nao encontrada'
    mutada = fonte.replace('ask_price', 'ask_prc', 1)
    assert mutada != fonte, 'fonte nao foi mutada'
    _, faltantes = _checar_colunas(mutada, conn)
    assert ('order_intents', 'ask_prc') in faltantes, f'checagem nao detectou coluna mutada; faltantes: {faltantes!r}'


def test_trava_colunas_reserva_reprova_fonte_mutada(conn):
    fonte = (_RAIZ / 'engine/application/forex_demo_reservation.py').read_text()
    mutada = fonte.replace('SELECT stake FROM decisions WHERE id=?', 'SELECT stake FROM decisions WHERE decision_id=?', 1)
    assert mutada != fonte, 'fonte nao foi mutada'
    _, faltantes = _checar_colunas(mutada, conn)
    assert ('decisions', 'decision_id') in faltantes, f'checagem nao detectou coluna mutada; faltantes: {faltantes!r}'


def test_trava_colunas_cobre_delete(conn):
    _, faltantes = _checar_colunas("conn.execute('DELETE FROM order_intents WHERE contract_id=?')", conn)
    assert faltantes == []


def test_trava_colunas_delete_reprova_coluna_inexistente(conn):
    _, faltantes = _checar_colunas("conn.execute('DELETE FROM order_intents WHERE contract_idx=?')", conn)
    assert faltantes == [('order_intents', 'contract_idx')]


ESTADOS_INTENT = {'intent', 'unknown', 'bought_unrecorded', 'bought', 'settled', 'resolved_no_buy'}

def _estados_check_schema():
    sql = (_RAIZ / 'engine/storage/schema_intents.sql').read_text()
    m = re.search(r"state\s+TEXT NOT NULL CHECK \(state IN \((.*?)\)\)", sql, re.S)
    assert m, 'CHECK de state nao encontrado em schema_intents.sql'
    return set(re.findall(r"'(\w+)'", m.group(1)))

def test_check_de_state_do_schema_pinado():
    assert _estados_check_schema() == ESTADOS_INTENT

def test_item16_so_insere_state_valido():
    fonte = (_RAIZ / 'tests/test_update1_item16_exposicao_moeda.py').read_text()
    usados = set(re.findall(r"'state':\s*'(\w+)'", fonte))
    assert usados, 'nenhum state encontrado no teste do item16'
    assert usados <= _estados_check_schema(), f'states fora do CHECK: {sorted(usados - _estados_check_schema())}'
