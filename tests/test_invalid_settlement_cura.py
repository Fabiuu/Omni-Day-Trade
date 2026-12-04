import hashlib
from decimal import Decimal
import pytest

import sqlite3
from pathlib import Path
import re


def _checar_colunas(fonte, conn):
    ignoradas = {'COUNT', 'COALESCE', 'ON', 'CONFLICT', 'DO', 'UPDATE', 'SET', 'VALUES'}
    encontradas = set()
    padroes = (
        r"SELECT\s+(.*?)\s+FROM\s+(\w+)(?:\s+WHERE\s+(\w+)\s*=\s*\?)?",
        r"INSERT\s+INTO\s+(\w+)\s*\((.*?)\)",
        r"UPDATE\s+(\w+)\s+SET\s+(.*?)(?:\s+WHERE\s+(\w+)\s*=\s*\?)?(?:['\"]|$)",
        r"DELETE\s+FROM\s+(\w+)\s+WHERE\s+(\w+)\s*=\s*\?",
    )
    for literal in re.findall(r"(['\"])(.*?)(?<!\\)\1", fonte, re.DOTALL):
        sql = literal[1]
        for i, match in enumerate(re.finditer(padroes[0], sql, re.IGNORECASE)):
            table, columns, where = match.group(2), match.group(1), match.group(3)
            encontradas.add(table.lower())
            for col in columns.split(','):
                name = col.strip().split('.')[-1].split()[-1]
                if name.upper() not in ignoradas and name.isidentifier() and '(' not in name:
                    encontradas.add((table.lower(), name.lower()))
            if where: encontradas.add((table.lower(), where.lower()))
        for match in re.finditer(padroes[1], sql, re.IGNORECASE):
            table, columns = match.groups(); encontradas.add(table.lower())
            encontradas.update((table.lower(), col.strip().lower()) for col in columns.split(','))
        for match in re.finditer(padroes[2], sql, re.IGNORECASE):
            table, assignments, where = match.groups(); encontradas.add(table.lower())
            for assignment in assignments.split(','):
                col = assignment.split('=', 1)[0].strip()
                if re.fullmatch(r'\w+', col): encontradas.add((table.lower(), col.lower()))
            if where: encontradas.add((table.lower(), where.lower()))
        for match in re.finditer(padroes[3], sql, re.IGNORECASE):
            table, col = match.groups(); encontradas.add(table.lower()); encontradas.add((table.lower(), col.lower()))
    tabelas = {item for item in encontradas if isinstance(item, str)}
    faltantes = []
    for table, column in (item for item in encontradas if isinstance(item, tuple)):
        existentes = {row[1].lower() for row in conn.execute(f'PRAGMA table_info({table})')}
        if column not in existentes: faltantes.append((table, column))
    return encontradas, faltantes


def test_colunas_do_heal_existem_no_schema(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'schema-check', 'settled', 2000, contract_id=555)
    heal_incomplete_settlements(conn, fetch_contract=lambda cid: None,
        log_cycle=lambda **kw: None, ja_logados=set())
    fonte = Path('engine/application/forex_settlement_heal.py').read_text()
    achadas, faltantes = _checar_colunas(fonte, conn)
    tabelas = {item for item in achadas if isinstance(item, str)}
    assert {'orders', 'contract_stake', 'order_intents', 'settle_heal_attempts'} <= tabelas, f'tabelas inspecionadas: {tabelas!r}'
    assert not faltantes, f'colunas ausentes: {faltantes!r}; tabelas: {tabelas!r}'


def test_trava_colunas_reprova_fonte_mutada(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'schema-check', 'settled', 2000, contract_id=555)
    heal_incomplete_settlements(conn, fetch_contract=lambda cid: None,
        log_cycle=lambda **kw: None, ja_logados=set())
    fonte = Path('engine/application/forex_settlement_heal.py').read_text()
    mutada = fonte.replace('FROM orders WHERE id=?', 'FROM orders WHERE order_id=?', 1)
    assert mutada != fonte
    _, faltantes = _checar_colunas(mutada, conn)
    assert ('orders', 'order_id') in faltantes, f'checagem nao detectou coluna mutada; faltantes: {faltantes!r}'


@pytest.mark.parametrize(('valor', 'esperado'), [
    (2.35, Decimal('2.35')),
    (3, Decimal('3')),
    ('2.35', Decimal('2.35')),
    (True, None),
    (False, None),
    (None, None),
    ('nan', None),
    (float('inf'), None),
    ('0', None),
    (0, None),
    (-1, None),
    ('-2.5', None),
    ('abc', None),
    (b'1', None),
    ([], None),
])
def test_stake_decimal_interpreta_stake_puramente(valor, esperado):
    from engine.application.forex_settlement_heal import _stake_decimal

    real = _stake_decimal(valor)
    assert real == esperado, f'valor={valor!r}, real={real!r}, esperado={esperado!r}'

@pytest.fixture
def conn(tmp_path):
    c = sqlite3.connect(tmp_path / 'intent.sqlite', isolation_level=None)
    c.executescript(Path('engine/storage/schema.sql').read_text())
    c.executescript(Path('engine/storage/schema_intents.sql').read_text())
    c.execute('CREATE ' + 'TABLE contract_stake(contract_id INTEGER PRIMARY KEY,stake TEXT NOT NULL)')
    c.execute("INSERT INTO decisions(id,signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(1,1,'call',0.8,60,1,1,'[]')")
    c.execute("INSERT INTO signals(id,symbol,epoch,regime,indicators) VALUES(1,'frxEURUSD',1,'test','{}')")
    yield c
    c.close()



def _seed(c, key, state, created, profit=None, epoch=None, contract_id=None, ask=1):
    c.execute(
        "INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,contract_id,settle_profit,settle_epoch,settle_digest,settle_status) VALUES(?,?,1,'p',?,?,?,?,?,?,?,?)",
        (key, 'eur', ask, created, state, contract_id, profit, epoch,
         'digest' if profit is not None else None, 'won' if profit is not None else None),
    )

def _line(conn):
    return conn.execute("SELECT settle_profit, settle_status, settle_epoch, settle_digest FROM order_intents WHERE contract_id=555").fetchone()


def test_duracao_max_cobre_maior_duracao_do_runner():
    from engine.application.forex_settlement_heal import DURACAO_MAX_S
    from engine.data.deriv_demo_readonly import CONTRATO_DURACAO_S

    assert DURACAO_MAX_S >= CONTRATO_DURACAO_S, (
        f'DURACAO_MAX_S={DURACAO_MAX_S}, CONTRATO_DURACAO_S={CONTRATO_DURACAO_S}'
    )


def test_cura_ok_preenche_trio_com_um_unico_update(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    updates = []
    conn.set_trace_callback(lambda statement: updates.append(statement) if statement.lstrip().upper().startswith('UPDATE ORDER_INTENTS') else None)
    logs = []
    result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: {'contract_id': 555, 'status': 'won', 'is_sold': 1, 'profit': 0.9, 'sell_time': 1700000121, 'date_expiry': 1700000100}, log_cycle=lambda **kw: logs.append(kw), ja_logados=set())
    assert _line(conn)[:3] == ('0.9', 'won', 1700000121)
    assert isinstance(_line(conn)[3], str) and _line(conn)[3]
    assert set(result) == {'curados', 'pendentes', 'sem_prova'}
    assert result['curados'] == [555] and result['pendentes'] == [] and result['sem_prova'] == []
    assert len(updates) == 1
    assert logs == []


def test_cura_falha_vira_sem_prova_e_loga_uma_vez(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    from engine.risk.manager import RiskManager, RiskLimits
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    before = _line(conn)
    logs = []
    def fetch(cid):
        raise RuntimeError('offline fake')
    logged = set()
    first = second = None
    for edge in range(1, 5):
        result = heal_incomplete_settlements(conn, fetch_contract=fetch, log_cycle=lambda **kw: logs.append(kw), ja_logados=logged)
        if edge < 4:
            assert result['pendentes'] == [555] and result['sem_prova'] == [] and result['falhas'] == {555: edge}
            assert len(logs) == 0
        else:
            assert result['sem_prova'] == [555] and result['pendentes'] == []
        if edge == 1: first = result
        if edge == 2: second = result
    assert _line(conn) != before
    assert len(logs) == 1 and logs[0]['gate_reason'] == 'invalid_settlement_sem_prova' and logs[0]['contract_id'] == 555
    conn.execute('BEGIN IMMEDIATE')
    result = RiskManager(limits=RiskLimits(), intent_conn=conn, scope='eur').forex_intent_exposure(conn, pair_scopes={'frxEURUSD':'eur','frxGBPUSD':'gbp','frxUSDJPY':'jpy'}, session_start_ms=1000, day_start_ms=1000)
    assert result.get('sem_prova', ()) == () and result['net_pnl_usd'] == '-1'


def test_cura_payload_nao_terminal_nao_grava(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    from engine.application.forex_settlement_heal import CARENCIA_NAO_TERMINAL_S
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    before = _line(conn)
    result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: {'contract_id':555, 'status':'open', 'is_sold':0, 'profit':0, 'date_expiry':1700000100}, log_cycle=lambda **kw: None, ja_logados=set(), now_s=1700000100+CARENCIA_NAO_TERMINAL_S)
    assert _line(conn) == before
    assert result['pendentes'] == [555] and result['sem_prova'] == [] and 'falhas' not in result
    assert conn.execute("SELECT falhas FROM settle_heal_attempts WHERE contract_id='555'").fetchone() is None


def test_nao_terminal_date_expiry_limite_e_depois_conta(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements, CARENCIA_NAO_TERMINAL_S
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    expiry = 1700000100
    fetch = lambda cid: {'contract_id': cid, 'status': 'open', 'is_sold': 0, 'profit': 0, 'date_expiry': expiry}
    edge = heal_incomplete_settlements(conn, fetch_contract=fetch, log_cycle=lambda **kw: None, ja_logados=set(), now_s=expiry+CARENCIA_NAO_TERMINAL_S)
    assert 'falhas' not in edge and edge['pendentes'] == [555]
    after = heal_incomplete_settlements(conn, fetch_contract=fetch, log_cycle=lambda **kw: None, ja_logados=set(), now_s=expiry+CARENCIA_NAO_TERMINAL_S+1)
    assert after['falhas'] == {555: 1} and after['pendentes'] == [555]


def test_nao_terminal_sem_expiry_usa_epoch_open_e_limite(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements, CARENCIA_NAO_TERMINAL_S, DURACAO_MAX_S
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    conn.execute("INSERT INTO orders(id,decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(7,1,555,1,1700000000,900,'open')")
    conn.execute("UPDATE order_intents SET order_id=7 WHERE contract_id=555")
    fetch = lambda cid: {'contract_id': cid, 'status': 'open', 'is_sold': 0, 'profit': 0}
    expiry = 1700000000 + DURACAO_MAX_S
    edge = heal_incomplete_settlements(conn, fetch_contract=fetch, log_cycle=lambda **kw: None, ja_logados=set(), now_s=expiry+CARENCIA_NAO_TERMINAL_S)
    assert 'falhas' not in edge and edge['pendentes'] == [555]
    after = heal_incomplete_settlements(conn, fetch_contract=fetch, log_cycle=lambda **kw: None, ja_logados=set(), now_s=expiry+CARENCIA_NAO_TERMINAL_S+1)
    assert after['falhas'] == {555: 1} and after['pendentes'] == [555]


def test_nao_terminal_sem_expiry_nem_order_usa_created_ms_e_limite(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements, CARENCIA_NAO_TERMINAL_S, DURACAO_MAX_S
    created_s = 1700000000
    _seed(conn, 'zumbi', 'settled', created_s * 1000 + 777, contract_id=555)
    fetch = lambda cid: {'contract_id': cid, 'status': 'open', 'is_sold': 0, 'profit': 0}
    expiry = created_s + DURACAO_MAX_S
    edge = heal_incomplete_settlements(conn, fetch_contract=fetch, log_cycle=lambda **kw: None, ja_logados=set(), now_s=expiry+CARENCIA_NAO_TERMINAL_S)
    assert 'falhas' not in edge and edge['pendentes'] == [555]
    assert conn.execute("SELECT falhas FROM settle_heal_attempts WHERE contract_id='555'").fetchone() is None
    after = heal_incomplete_settlements(conn, fetch_contract=fetch, log_cycle=lambda **kw: None, ja_logados=set(), now_s=expiry+CARENCIA_NAO_TERMINAL_S+1)
    assert after['falhas'] == {555: 1} and after['pendentes'] == [555]


def test_nao_terminal_created_ms_invalido_sem_expiry_nem_order_conta_fail_closed(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    conn.execute('UPDATE order_intents SET created_ms=0 WHERE contract_id=555')
    result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: {'contract_id': cid, 'status': 'open', 'is_sold': 0, 'profit': 0}, log_cycle=lambda **kw: None, ja_logados=set(), now_s=1)
    assert result['falhas'] == {555: 1} and result['pendentes'] == [555]


def test_nao_terminal_expiry_precedencia_payload_sobre_epoch_open_e_created_ms(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements, CARENCIA_NAO_TERMINAL_S, DURACAO_MAX_S
    created_s = 1700000000
    _seed(conn, 'zumbi', 'settled', created_s * 1000, contract_id=555)
    conn.execute("INSERT INTO orders(id,decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(7,1,555,1,1800000000,900,'open')")
    conn.execute("UPDATE order_intents SET order_id=7 WHERE contract_id=555")
    fetch = lambda cid: {'contract_id': cid, 'status': 'open', 'is_sold': 0, 'profit': 0}
    # created_ms would already be expired here; epoch_open is the authoritative fallback.
    epoch_expiry = 1800000000 + DURACAO_MAX_S
    edge = heal_incomplete_settlements(conn, fetch_contract=fetch, log_cycle=lambda **kw: None, ja_logados=set(), now_s=epoch_expiry+CARENCIA_NAO_TERMINAL_S)
    assert 'falhas' not in edge and edge['pendentes'] == [555]
    # A payload expiry takes precedence over both database sources.
    payload_expiry = 1700001000
    payload_fetch = lambda cid: {'contract_id': cid, 'status': 'open', 'is_sold': 0, 'profit': 0, 'date_expiry': payload_expiry}
    payload_edge = heal_incomplete_settlements(conn, fetch_contract=payload_fetch, log_cycle=lambda **kw: None, ja_logados=set(), now_s=payload_expiry+CARENCIA_NAO_TERMINAL_S)
    assert 'falhas' not in payload_edge and payload_edge['pendentes'] == [555]
    payload_after = heal_incomplete_settlements(conn, fetch_contract=payload_fetch, log_cycle=lambda **kw: None, ja_logados=set(), now_s=payload_expiry+CARENCIA_NAO_TERMINAL_S+1)
    assert payload_after['falhas'] == {555: 1} and payload_after['pendentes'] == [555]


def test_promocao_sem_prova_com_rowcount_zero_nao_anexa_nem_loga(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements

    class CursorFalso:
        rowcount = 0

    class ConnProxy:
        def __init__(self, wrapped):
            self.wrapped = wrapped

        def __getattr__(self, name):
            return getattr(self.wrapped, name)

        def execute(self, sql, *args, **kwargs):
            if sql.startswith("UPDATE order_intents SET state='settled',settle_status='lost'"):
                return CursorFalso()
            return self.wrapped.execute(sql, *args, **kwargs)

    _seed(conn, 'rowcount-zero', 'settled', 2000, contract_id=555)
    before = conn.execute(
        "SELECT state,settle_status FROM order_intents WHERE contract_id=555"
    ).fetchone()
    proxy = ConnProxy(conn)
    logs = []
    result = None
    for attempt in range(1, 5):
        result = heal_incomplete_settlements(
            proxy, fetch_contract=lambda cid: (_ for _ in ()).throw(RuntimeError('offline fake')),
            log_cycle=lambda **kw: logs.append(kw), ja_logados=set(), now_s=1700000100,
        )
        if attempt < 4:
            assert result['pendentes'] == [555], f"tentativa={attempt}, result={result!r}"

    actual = conn.execute(
        "SELECT state,settle_status FROM order_intents WHERE contract_id=555"
    ).fetchone()
    falhas = conn.execute(
        "SELECT falhas FROM settle_heal_attempts WHERE contract_id='555'"
    ).fetchone()
    sem_prova_logs = [kw for kw in logs if kw.get('gate_reason') == 'invalid_settlement_sem_prova']
    assert result['sem_prova'] == [], f"result={result!r}"
    assert sem_prova_logs == [], f"logs={logs!r}"
    assert actual == before, f"estado antes={before!r}, depois={actual!r}"
    assert falhas is not None and falhas[0] == 4, f"falhas={falhas!r}"
def test_quatro_nao_terminais_apos_carencia_promovem_sem_prova(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements, CARENCIA_NAO_TERMINAL_S
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    expiry = 1700000100
    fetch = lambda cid: {'contract_id': cid, 'status': 'open', 'is_sold': 0, 'profit': 0, 'date_expiry': expiry}
    results = [heal_incomplete_settlements(conn, fetch_contract=fetch, log_cycle=lambda **kw: None, ja_logados=set(), now_s=expiry+CARENCIA_NAO_TERMINAL_S+1) for _ in range(4)]
    assert results[-1]['sem_prova'] == [555] and results[-1]['pendentes'] == []
    row = conn.execute("SELECT state, settle_profit, settle_status FROM order_intents WHERE contract_id=555").fetchone()
    assert row == ('settled', '-1', 'lost')


def test_cura_usa_date_expiry_se_nao_ha_sell_time(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: {'contract_id':555, 'status':'lost', 'is_sold':1, 'profit':-1, 'date_expiry':1700000100}, log_cycle=lambda **kw: None, ja_logados=set())
    assert result['curados'] == [555]
    assert _line(conn)[2] == 1700000100


def test_t12_rearm_sem_sell_time_grava_trio_completo_com_origem_read_at(tmp_path):
    from test_buy_latch_durable import _unknown_intent_with_latch, _ro_result
    from engine.execution.buy_latch import RearmEvidence
    from engine.application.forex_settlement_heal import heal_incomplete_settlements  # noqa: F401
    port, s, t, c, key = _unknown_intent_with_latch(tmp_path)
    c.isolation_level = None
    evidence = _ro_result(s, 555)
    port.rearm_durable(RearmEvidence(key, 555, evidence))
    line = c.execute('SELECT scope,state,settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=555').fetchone()
    assert line[1] == 'settled' and line[2:5] == ('0.9', 'won', evidence.read_at_ms//1000), f'linha real apos rearm: {line!r}'
    expected_digest = hashlib.sha256(f'rearm:read_at|{key}|555|won|0.9|{evidence.read_at_ms//1000}'.encode()).hexdigest()
    assert line[5] == expected_digest, f'contrato/origem real do digest: {line!r}'
    from engine.risk.manager import RiskManager, RiskLimits
    c.execute('BEGIN IMMEDIATE')
    result = RiskManager(limits=RiskLimits(), intent_conn=c, scope='eur').forex_intent_exposure(c, pair_scopes={'frxEURUSD':line[0],'frxGBPUSD':'gbp-distinct','frxUSDJPY':'jpy-distinct'}, session_start_ms=1, day_start_ms=1)
    assert result['net_pnl_usd'] == '0.9', f'projecao real: {result!r}'


@pytest.mark.parametrize(('profit', 'expected', 'canonical'), [(0.5, 'won', '0.5'), (-0.5, 'lost', '-0.5'), (0, 'tie', '0')])
def test_rearm_sold_status_mapeia_por_sinal_do_profit(tmp_path, profit, expected, canonical):
    from test_buy_latch_durable import _unknown_intent_with_latch, _ro_result
    from engine.execution.buy_latch import RearmEvidence
    from engine.risk.manager import RiskManager, RiskLimits
    port, s, t, c, key = _unknown_intent_with_latch(tmp_path)
    evidence = _ro_result(s, 555, status='sold', sold=True)
    evidence = evidence.__class__(**{**evidence.__dict__, 'payload': ((555, 'sold', float(profit), True),)})
    port.rearm_durable(RearmEvidence(key, 555, evidence))
    line = c.execute('SELECT scope,state,settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=555').fetchone()
    assert line[3] == expected and line[2] == canonical, f'linha real apos rearm: {line!r}; esperado status={expected}, profit={canonical!r}'
    c.isolation_level = None
    c.execute('BEGIN IMMEDIATE')
    result = RiskManager(limits=RiskLimits(), intent_conn=c, scope='eur').forex_intent_exposure(c, pair_scopes={'frxEURUSD':line[0],'frxGBPUSD':'gbp-distinct','frxUSDJPY':'jpy-distinct'}, session_start_ms=1, day_start_ms=1)
    assert result['net_pnl_usd'] == canonical, f'projecao real: {result!r}; esperado net={canonical!r}'


def test_t13_retry_proxima_borda_curada_sem_relogar(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn,'zumbi','settled',2000,contract_id=555); logs=[]; calls=[]; logged=set()
    def fetch(cid):
        calls.append(cid)
        if len(calls)==1: raise TimeoutError('fake')
        return {'contract_id':cid,'status':'won','is_sold':1,'profit':0.9,'sell_time':1700000121}
    one=heal_incomplete_settlements(conn,fetch_contract=fetch,log_cycle=lambda **kw:logs.append(kw),ja_logados=logged)
    assert one['pendentes']==[555] and one['sem_prova']==[], f'primeira borda real: {one!r}'
    two=heal_incomplete_settlements(conn,fetch_contract=fetch,log_cycle=lambda **kw:logs.append(kw),ja_logados=logged)
    assert two['curados']==[555], f'segunda borda real: {two!r}'
    assert logs==[] and _line(conn)[:3]==('0.9','won',1700000121) and isinstance(_line(conn)[3], str) and _line(conn)[3], f'logs/linha reais: {logs!r}, {_line(conn)!r}'


def test_t14_timeout_s_encaminhado_e_excecao_absorvida(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn,'zumbi','settled',2000,contract_id=555); before=_line(conn); received=[]
    def fetch(cid, *, timeout_s): received.append(timeout_s); raise TimeoutError('fake')
    result=heal_incomplete_settlements(conn,fetch_contract=fetch,log_cycle=lambda **kw:None,ja_logados=set(),timeout_s=0.25)
    assert received==[0.25] and set(result)=={'curados','pendentes','sem_prova','falhas'} and result['curados']==[] and result['pendentes']==[555] and result['sem_prova']==[] and result['falhas']=={555:1} and _line(conn)==before, f'timeout/resultado/linha reais: {received!r}, {result!r}, {_line(conn)!r}'


def test_t15_heal_so_atualiza_order_intents(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn,'zumbi','settled',2000,contract_id=555); statements=[]
    conn.set_trace_callback(statements.append)
    heal_incomplete_settlements(conn,fetch_contract=lambda cid:None,log_cycle=lambda **kw:None,ja_logados=set())
    writes=[s for s in statements if s.lstrip().upper().startswith(('UPDATE','INSERT','DELETE','CREATE TABLE'))]
    allowed=[]
    for statement in writes:
        upper=statement.lstrip().upper()
        if upper.startswith('UPDATE ORDER_INTENTS'): allowed.append(True)
        elif 'SETTLE_HEAL_ATTEMPTS' in upper and upper.startswith(('CREATE TABLE','INSERT','UPDATE','DELETE')): allowed.append(True)
        else: allowed.append(False)
    assert all(allowed), f'escritas reais: {writes!r}'


def test_t16_fora_janela_log_deduplicado_pelo_chamador(conn):
    from test_forex_session_net_risk import risk
    _seed(conn,'zumbi','settled',500,contract_id=777); logged=set(); logs=[]
    def on(cid):
        if cid not in logged:
            logged.add(cid); logs.append({'gate_reason':'invalid_settlement_fora_janela','contract_id':cid})
    conn.execute('BEGIN IMMEDIATE')
    for _ in range(3): risk().forex_intent_exposure(conn,pair_scopes={'frxEURUSD':'eur','frxGBPUSD':'gbp','frxUSDJPY':'jpy'},session_start_ms=1000,day_start_ms=1000,on_fora_janela=on)
    assert logs==[{'gate_reason':'invalid_settlement_fora_janela','contract_id':777}], f'logs reais: {logs!r}'


def test_t17_quatro_falhas_consecutivas_promovem_sem_prova_e_nao_retentam(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    before = _line(conn)
    calls, logs, statements = [], [], []
    failures = {}
    conn.set_trace_callback(statements.append)

    def fetch(cid):
        calls.append(cid)
        if len(calls) == 1:
            raise RuntimeError('fake failure')
        if len(calls) == 2:
            raise RuntimeError('fake failure')
        if len(calls) == 3:
            raise TimeoutError('fake timeout')
        if len(calls) == 4:
            return None
        pytest.fail(f'fetch_contract chamado apos terminalizacao: {calls!r}')

    for edge in range(1, 4):
        result = heal_incomplete_settlements(
            conn, fetch_contract=fetch, log_cycle=lambda **kw: logs.append(kw),
            ja_logados=set(), max_falhas=4, falhas=failures,
        )
        assert set(result)=={'curados','pendentes','sem_prova','falhas'} and result['curados']==[] and result['pendentes']==[555] and result['sem_prova']==[] and result['falhas']=={555:edge}, f'borda {edge}, resultado real: {result!r}'
        assert _line(conn) == before, f'borda {edge}, linha real: {_line(conn)!r}'
    result = heal_incomplete_settlements(
        conn, fetch_contract=fetch, log_cycle=lambda **kw: logs.append(kw),
        ja_logados=set(), max_falhas=4, falhas=failures,
    )
    assert result == {'curados': [], 'pendentes': [], 'sem_prova': [555]}, f'borda 4, resultado real: {result!r}'
    row = conn.execute('SELECT state,settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=555').fetchone()
    expected_digest = hashlib.sha256(f"heal:sem_prova|zumbi|555|lost|-1|{row[3]}".encode()).hexdigest()
    assert row == ('settled', '-1', 'lost', row[3], expected_digest) and type(row[3]) is int and row[3] > 0, f'borda 4, linha real: {row!r}'
    writes = [s for s in statements if s.lstrip().upper().startswith('UPDATE ORDER_INTENTS')]
    assert len(writes) == 1, f'UPDATEs reais: {writes!r}'
    assert logs == [{'gate_reason': 'invalid_settlement_sem_prova', 'contract_id': 555}], f'logs reais: {logs!r}'
    result = heal_incomplete_settlements(
        conn, fetch_contract=fetch, log_cycle=lambda **kw: logs.append(kw),
        ja_logados=set(), max_falhas=4, falhas=failures,
    )
    assert set(result)=={'curados','pendentes','sem_prova'} and result['curados']==[] and result['pendentes']==[] and result['sem_prova']==[], f'borda 5, resultado real: {result!r}'
    assert calls == [555] * 4 and len(logs) == 1 and len(writes) == 1, f'chamadas/logs/escritas reais: {calls!r}, {logs!r}, {writes!r}'


def test_t17_sucesso_entre_falhas_zera_contador(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    failures, logs, calls = {}, [], []

    def fetch(cid):
        calls.append(cid)
        if len(calls) in (1, 2, 4):
            raise RuntimeError('fake failure')
        if len(calls) == 3:
            return {'contract_id': cid, 'status': 'won', 'is_sold': 1, 'profit': 0.9, 'sell_time': 1700000121}
        pytest.fail(f'fetch_contract chamado apos cura: {calls!r}')

    results = []
    for _ in range(4):
        results.append(heal_incomplete_settlements(
            conn, fetch_contract=fetch, log_cycle=lambda **kw: logs.append(kw),
            ja_logados=set(), max_falhas=4, falhas=failures,
        ))
    assert set(results[0])=={'curados','pendentes','sem_prova','falhas'} and results[0]['curados']==[] and results[0]['pendentes']==[555] and results[0]['sem_prova']==[] and results[0]['falhas']=={555:1}, f'borda 1 real: {results[0]!r}'
    assert set(results[1])=={'curados','pendentes','sem_prova','falhas'} and results[1]['curados']==[] and results[1]['pendentes']==[555] and results[1]['sem_prova']==[] and results[1]['falhas']=={555:2}, f'borda 2 real: {results[1]!r}'
    assert set(results[2])=={'curados','pendentes','sem_prova'} and results[2]['curados']==[555] and results[2]['pendentes']==[] and results[2]['sem_prova']==[], f'borda 3 real: {results[2]!r}'
    assert failures.get(555, 0) == 0, f'contador real apos sucesso: {failures!r}'
    assert set(results[3])=={'curados','pendentes','sem_prova'} and results[3]['curados']==[] and results[3]['pendentes']==[] and results[3]['sem_prova']==[], f'borda 4 real: {results[3]!r}'
    assert _line(conn)[:3] == ('0.9', 'won', 1700000121), f'trio real: {_line(conn)!r}'
    assert logs == [], f'logs reais: {logs!r}'


@pytest.mark.asyncio
async def test_t4_falha_injetada_apos_escrita_deixa_linha_intacta(tmp_path):
    from test_forex_demo_terminal import terminal, apply_demo_profit_table
    con,ctx,binding,kw=await terminal(tmp_path)
    con.execute("CREATE TRIGGER fail_terminal_outbox BEFORE INSERT ON forex_demo_terminal_outbox BEGIN SELECT RAISE(ABORT,'fake failure'); END")
    with pytest.raises(Exception): apply_demo_profit_table(**kw)
    state=con.execute('SELECT state,settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents').fetchone()
    assert state == ('bought_unrecorded', None, None, None, None), f'linha real apos falha injetada: {state!r}'


def test_t12b_rearm_nao_terminal_nao_grava_trio(tmp_path):
    from test_buy_latch_durable import _unknown_intent_with_latch, _ro_result
    from engine.execution.buy_latch import RearmEvidence
    port, s, t, c, key = _unknown_intent_with_latch(tmp_path)
    before = c.execute('SELECT state,settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=555').fetchone()
    try:
        port.rearm_durable(RearmEvidence(key, 555, _ro_result(s, 555, status='open', sold=0)))
    except Exception:
        pass
    after = c.execute('SELECT state,settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=555').fetchone()
    assert after == before, f'linha real apos evidencia nao terminal: {after!r}'


def test_trava_allow_fixture_default_false():
    import inspect
    from engine.risk.manager import RiskManager
    params = inspect.signature(RiskManager.__init__).parameters
    assert params['allow_fixture_no_intent_conn'].default is False
    assert params['limits'].default is inspect.Parameter.empty


def test_r17_ultimo_erro_truncado_e_log_deduplicado_por_tipo(conn, caplog):
    import logging
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'key', 'settled', 2000, contract_id=555)
    message = 'x' * 120
    logs, logged = [], set()
    caplog.set_level(logging.DEBUG, logger='engine.application.forex_settlement_heal')
    for index, error in enumerate((RuntimeError(message), RuntimeError('second'), ValueError('different'))):
        def fetch(cid, error=error):
            raise error
        heal_incomplete_settlements(conn, fetch_contract=fetch,
            log_cycle=lambda **kw: logs.append(kw), ja_logados=logged, max_falhas=10)
        assert len([r for r in caplog.records if r.name == 'engine.application.forex_settlement_heal']) == (1 if index < 2 else 2)
        assert conn.execute("SELECT ultimo_erro FROM settle_heal_attempts WHERE contract_id='555'").fetchone() == (
            f'{type(error).__name__}: {str(error)[:80]}',)
    records = [r for r in caplog.records if r.name == 'engine.application.forex_settlement_heal']
    assert len(records) == 2
    assert 'erro_tipo=RuntimeError' in records[0].getMessage() and 'contract_id=555' in records[0].getMessage()
    assert 'erro_tipo=ValueError' in records[1].getMessage() and 'contract_id=555' in records[1].getMessage()
    assert all(item.get('gate_reason') != 'invalid_settlement_heal_erro' for item in logs)
    result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: {'contract_id':cid,'status':'won','is_sold':1,'profit':1,'sell_time':1700000121},
        log_cycle=lambda **kw: logs.append(kw), ja_logados=logged)
    assert result['curados'] == [555]
    assert conn.execute("SELECT 1 FROM settle_heal_attempts WHERE contract_id='555'").fetchone() is None


def test_r17_sem_preco_na_quarta_falha_registra_pendente_e_log_unico(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'key', 'settled', 2000, contract_id=555, ask='NaN')
    logs, logged = [], set()
    for _ in range(4):
        result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: None,
            log_cycle=lambda **kw: logs.append(kw), ja_logados=logged)
    assert result['sem_prova'] == [] and result['pendentes'] == [555]
    assert result.get('sem_preco') == [555]
    assert 'falhas' in result and result['falhas'] == {555: 4}
    assert conn.execute("SELECT state FROM order_intents WHERE contract_id=555").fetchone() == ('settled',)
    assert logs == [{'gate_reason': 'invalid_settlement_sem_preco', 'contract_id': 555}]
    heal_incomplete_settlements(conn, fetch_contract=lambda cid: None,
        log_cycle=lambda **kw: logs.append(kw), ja_logados=logged)
    assert len(logs) == 1


def test_r17_nao_terminal_nao_incrementa_contador_nem_promove(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'key', 'settled', 2000, contract_id=555)
    before = _line(conn)
    date_expiry = 1700000100
    for _ in range(10):
        result = heal_incomplete_settlements(conn,
            fetch_contract=lambda cid: {'contract_id':cid,'is_sold':False,'status':'open','date_expiry':date_expiry},
            log_cycle=lambda **kw: pytest.fail(f'log inesperado: {kw!r}'), ja_logados=set(), now_s=date_expiry)
        assert result['pendentes'] == [555] and 'falhas' not in result
        assert conn.execute("SELECT 1 FROM settle_heal_attempts WHERE contract_id='555'").fetchone() is None
        assert _line(conn) == before
    result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: (_ for _ in ()).throw(RuntimeError('fake')),
        log_cycle=lambda **kw: None, ja_logados=set())
    assert result['falhas'] == {555: 1} and result['pendentes'] == [555]


def test_trava_forex_intent_exposure_guard_isolation_level(conn):
    from test_invalid_settlement_zumbi import _project
    import sqlite3
    from engine.execution.executor import install_intent_schema
    c = sqlite3.connect(':memory:', isolation_level='DEFERRED')
    install_intent_schema(c)
    c.execute('BEGIN IMMEDIATE')
    with pytest.raises(ValueError, match='caller_transaction_required'):
        _project(c)
    c.close()


def test_contador_sobrevive_ao_reinicio(tmp_path):
    import sqlite3
    from engine.execution.executor import install_intent_schema
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    path = tmp_path / 'persistent.sqlite'
    c = sqlite3.connect(path, isolation_level=None); install_intent_schema(c); _seed(c,'zumbi','settled',2000,contract_id=555)
    failures={}; logs=[]
    for _ in range(3):
        heal_incomplete_settlements(c,fetch_contract=lambda cid: (_ for _ in ()).throw(RuntimeError('offline fake')),log_cycle=lambda **kw:logs.append(kw),ja_logados=set(),falhas=failures,max_falhas=4)
    c.close()
    c = sqlite3.connect(path, isolation_level=None)
    result=heal_incomplete_settlements(c,fetch_contract=lambda cid: (_ for _ in ()).throw(RuntimeError('offline fake')),log_cycle=lambda **kw:logs.append(kw),ja_logados=set(),falhas={},max_falhas=4)
    assert result['sem_prova']==[555], f'promocao real: {result!r}'
    promoted=c.execute("SELECT state,settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=555").fetchone()
    assert promoted[0]=='settled' and promoted[1:3]==('-1','lost') and promoted[3]>0 and promoted[4]==hashlib.sha256(f"heal:sem_prova|zumbi|555|lost|-1|{promoted[3]}".encode()).hexdigest(), f'linha real: {promoted!r}'
    assert len(logs)==1, f'logs reais: {logs!r}'
    c.close()


def test_sucesso_zera_contador_persistido(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn,'zumbi','settled',2000,contract_id=555)
    heal_incomplete_settlements(conn,fetch_contract=lambda cid: (_ for _ in ()).throw(RuntimeError('offline fake')),log_cycle=lambda **kw:None,ja_logados=set(),falhas={},max_falhas=4)
    result=heal_incomplete_settlements(conn,fetch_contract=lambda cid:{'contract_id':cid,'status':'won','is_sold':1,'profit':0.9,'sell_time':1700000121},log_cycle=lambda **kw:None,ja_logados=set(),falhas={},max_falhas=4)
    exists=conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='settle_heal_attempts'").fetchone()[0]
    count=conn.execute('SELECT count(*) FROM settle_heal_attempts WHERE contract_id=\'555\'').fetchone()[0] if exists else None
    assert result['curados']==[555] and count==0, f'resultado/contador real: {result!r}, {count!r}'


def test_promocao_e_contador_atomicos(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn,'zumbi','settled',2000,contract_id=555); failures={}
    for _ in range(3): heal_incomplete_settlements(conn,fetch_contract=lambda cid: (_ for _ in ()).throw(RuntimeError('offline fake')),log_cycle=lambda **kw:None,ja_logados=set(),falhas=failures,max_falhas=4)
    conn.set_trace_callback(lambda sql: (_ for _ in ()).throw(RuntimeError('injected fake')) if sql.lstrip().upper().startswith('UPDATE ORDER_INTENTS SET STATE=\'SETTLED\',SETTLE_STATUS=\'LOST\'') else None)
    try: heal_incomplete_settlements(conn,fetch_contract=lambda cid: (_ for _ in ()).throw(RuntimeError('offline fake')),log_cycle=lambda **kw:None,ja_logados=set(),falhas=failures,max_falhas=4)
    except Exception: pass
    conn.set_trace_callback(None)
    row=conn.execute('SELECT state FROM order_intents WHERE contract_id=555').fetchone()
    table=conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='settle_heal_attempts'").fetchone()[0]
    row_c = conn.execute("SELECT falhas FROM settle_heal_attempts WHERE contract_id='555'").fetchone() if table else None
    assert row == ('settled',), f'estado real apos promocao: {row!r}'
    assert row_c is None, f'contador deveria ser apagado apos promocao: {row_c!r}'


def test_heal_expoe_falhas_atuais(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn,'zumbi','settled',2000,contract_id=555); failures={}
    result=None
    for _ in range(2): result=heal_incomplete_settlements(conn,fetch_contract=lambda cid: (_ for _ in ()).throw(RuntimeError('offline fake')),log_cycle=lambda **kw:None,ja_logados=set(),falhas=failures,max_falhas=4)
    assert result.get('falhas')=={555:2}, f'resultado real: {result!r}'
    conn.execute("DELETE FROM order_intents WHERE contract_id=555")
    empty=heal_incomplete_settlements(conn,fetch_contract=lambda cid:None,log_cycle=lambda **kw:None,ja_logados=set(),falhas={},max_falhas=4)
    assert 'falhas' not in empty, f'resultado vazio real: {empty!r}'


def test_heal_nao_cria_tabela_sem_linhas_incompletas(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    heal_incomplete_settlements(conn,fetch_contract=lambda cid:None,log_cycle=lambda **kw:None,ja_logados=set())
    count=conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='settle_heal_attempts'").fetchone()[0]
    assert count==0, f'tabela settle_heal_attempts real: {count!r}'


@pytest.mark.parametrize(('status','profit','expected'), [('won',0.9,'won'),('lost',-0.5,'lost'),('sold',0.5,'won'),('sold',-0.5,'lost'),('sold',0,'tie'),('won',0.0,'tie')])
def test_helper_terminal_e_profit_canonico(status, profit, expected):
    from engine.application.forex_settle_trio import derive_settle_trio
    got=derive_settle_trio(intent_key='key',contract_id=555,status=status,is_sold=True,profit=profit,sell_time=1700000121)
    canonical=format(Decimal(str(profit)).normalize(),'f')
    assert got is not None and set(got)=={'profit','status','epoch','origin'} and (got['profit'],got['status'])==(canonical,expected), f'trio real: {got!r}'


@pytest.mark.parametrize(('kw','epoch','origin'), [({'sell_time':1700000121,'date_expiry':1700000100,'read_at_ms':1700000200000},1700000121,'sell_time'),({'date_expiry':1700000100,'read_at_ms':1700000200000},1700000100,'date_expiry'),({'read_at_ms':1700000200000},1700000200,'read_at')])
def test_helper_epoch_prioridade_e_unidade(kw, epoch, origin):
    from engine.application.forex_settle_trio import derive_settle_trio
    got=derive_settle_trio(intent_key='key',contract_id=555,status='won',is_sold=True,profit=1,**kw)
    assert got is not None and (got['epoch'],got['origin'])==(epoch,origin), f'trio real: {got!r}'
    for args in ({**kw,'sell_time':1700000000000}, {'sell_time':1700000000000}):
        value=derive_settle_trio(intent_key='key',contract_id=555,status='won',is_sold=True,profit=1,**args)
        assert value is None, f'epoch ms real: {value!r}'
    for status,sold,profit in [('won',False,1),('open',True,1),('won',True,True),('won',True,float('nan'))]:
        value=derive_settle_trio(intent_key='key',contract_id=555,status=status,is_sold=sold,profit=profit,sell_time=1700000121)
        assert value is None, f'entrada invalida real: {value!r}'


@pytest.mark.parametrize(('profit','status'), [(0.5,'won'),(-0.5,'lost'),(0,'tie')])
def test_heal_sold_mapeia_por_sinal_do_profit(conn, profit, status):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    from engine.risk.manager import RiskManager, RiskLimits
    _seed(conn,'zumbi','settled',2000,contract_id=555)
    result=heal_incomplete_settlements(conn,fetch_contract=lambda cid:{'contract_id':cid,'status':'sold','is_sold':True,'profit':profit,'sell_time':1700000121},log_cycle=lambda **kw:None,ja_logados=set())
    row=conn.execute('SELECT scope,settle_profit,settle_status FROM order_intents WHERE contract_id=555').fetchone()
    assert result['curados']==[555] and row[1:]==('0' if profit==0 else str(profit),status), f'cura/linha real: {result!r}, {row!r}'
    conn.execute('BEGIN IMMEDIATE')
    exposure=RiskManager(limits=RiskLimits(),intent_conn=conn,scope='eur').forex_intent_exposure(conn,pair_scopes={'frxEURUSD':row[0],'frxGBPUSD':'gbp-distinct','frxUSDJPY':'jpy-distinct'},session_start_ms=1,day_start_ms=1)
    assert exposure['net_pnl_usd']==('0' if profit==0 else str(profit)), f'exposure real: {exposure!r}'


@pytest.mark.parametrize(('payload','expected'), [({'sell_time':1700000121,'date_expiry':1700000100},1700000121),({'date_expiry':1700000100},1700000100),({'read_at_ms':1700000200000},1700000200)])
def test_heal_epoch_em_segundos_de_sell_time_date_expiry_read_at(conn,payload,expected):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn,'zumbi','settled',2000,contract_id=555)
    result=heal_incomplete_settlements(conn,fetch_contract=lambda cid:{'contract_id':cid,'status':'won','is_sold':True,'profit':1,**payload},log_cycle=lambda **kw:None,ja_logados=set())
    epoch=conn.execute('SELECT settle_epoch FROM order_intents WHERE contract_id=555').fetchone()[0]
    assert result['curados']==[555] and epoch==expected and epoch<10**11, f'cura/epoch real: {result!r}, {epoch!r}'


def test_rearm_e_heal_geram_o_mesmo_trio(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    from engine.application.forex_settle_trio import derive_settle_trio
    values=dict(intent_key='key',contract_id=555,status='won',is_sold=True,profit=0.9,sell_time=1700000121)
    rearm=derive_settle_trio(**values)
    _seed(conn,'zumbi','settled',2000,contract_id=555)
    heal_incomplete_settlements(conn,fetch_contract=lambda cid:{'contract_id':cid,'status':'won','is_sold':True,'profit':0.9,'sell_time':1700000121},log_cycle=lambda **kw:None,ja_logados=set())
    row=conn.execute('SELECT settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=555').fetchone()
    assert rearm is not None
    expected_digest = hashlib.sha256(f"heal:{rearm['origin']}|zumbi|555|{rearm['status']}|{rearm['profit']}|{rearm['epoch']}".encode()).hexdigest()
    assert row[:3]==(rearm['profit'],rearm['status'],rearm['epoch']) and row[3]==expected_digest, f'rearm/heal reais: {rearm!r}, {row!r}'


def test_settle_digest_formula_e_fonte():
    from engine.application.forex_settle_trio import settle_digest
    args=dict(intent_key='key', contract_id=555, status='won', profit='0.9', epoch=1700000121, origin='sell_time')
    for source in ('rearm','heal'):
        material=f"{source}:sell_time|key|555|won|0.9|1700000121"
        assert settle_digest(source, **args)==hashlib.sha256(material.encode()).hexdigest()
    assert settle_digest('rearm', **args) != settle_digest('heal', **args)
    for invalid_source in ('operator_adopt', 'adopt', 'other'):
        with pytest.raises(ValueError):
            settle_digest(invalid_source, **args)


def test_settle_digest_compativel_com_formato_adopt(tmp_path):
    from engine.execution.executor import Executor, open_intent_conn, pending_intents, resolve_intent_adopt
    from engine.execution.executor import install_intent_schema
    from engine.models import Candidate, Decision, Direction, Regime, SignalSet
    from engine.storage.db import connect as storage_connect

    class Broker:
        fixture_only = True

        def __init__(self):
            self.accepted = 0

        async def call(self, req):
            if 'proposal' in req:
                return {'proposal': {'id': 'P1', 'ask_price': 10.0}}
            if 'buy' in req:
                self.accepted += 1
                raise RuntimeError('fake response loss')
            if 'portfolio' in req:
                return {'portfolio': {'contracts': []}}
            raise AssertionError(req)

    path = str(tmp_path / 'adopt.db')
    conn = storage_connect(path)
    install_intent_schema(conn)
    signal_id = conn.execute(
        "INSERT INTO signals (symbol, epoch, regime, indicators) VALUES ('R_100', 1, 'trend', '{}')"
    ).lastrowid
    conn.execute(
        "INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons) "
        "VALUES (?, 'CALL', 0.9, 300, 1, 10, '[]')", (signal_id,)
    )
    conn.commit()
    decision = Decision(
        Candidate(SignalSet('R_100', 1, {}, Regime('trend')), Direction('CALL'), 0.9, 300),
        [], True, 10.0,
    )
    ex = Executor(Broker(), conn, intent_conn=open_intent_conn(path))
    with pytest.raises(RuntimeError):
        import asyncio
        asyncio.run(ex.execute(decision))
    key = pending_intents(conn)[0]['idempotency_key']
    settle_epoch = 1_800_000_300
    resolve_intent_adopt(ex._ic(), key, contract_id=777, buy_price=10.0,
                         epoch_open=1_800_000_000, duration_s=300, status='won',
                         evidence='fixture evidence', settle_profit='0.88', settle_epoch=settle_epoch)
    row = conn.execute(
        'SELECT settle_digest, settle_profit, settle_epoch FROM order_intents WHERE contract_id=777'
    ).fetchone()
    digest, profit, epoch = row
    actual_material = f'operator_adopt|{key}|777|won|{profit}|{epoch}'
    expected_adopt_digest = hashlib.sha256(actual_material.encode()).hexdigest()
    assert digest == expected_adopt_digest, f'digest real do adopt: {digest!r}; material real: {actual_material!r}'

    from engine.application.forex_settle_trio import settle_digest
    heal_material = f'heal:read_at|{key}|777|won|{profit}|{epoch}'
    heal_digest = settle_digest(
        'heal', intent_key=key, contract_id=777, status='won', profit=profit,
        epoch=epoch, origin='read_at',
    )
    assert heal_digest == hashlib.sha256(heal_material.encode()).hexdigest(), (
        f'digest real heal: {heal_digest!r}; material real: {heal_material!r}'
    )
    assert heal_digest != digest, f'digest heal real {heal_digest!r} igual ao digest adopt real {digest!r}'
    assert actual_material.split('|')[1:] == heal_material.split('|')[1:], (
        f'material adopt real: {actual_material!r}; material heal real: {heal_material!r}'
    )


def test_heal_nunca_usa_pragma_e_linha_passa_no_check(conn):
    import inspect
    from engine.application import forex_settlement_heal as heal
    _seed(conn, 'zumbi', 'settled', 2000, contract_id=555)
    source=inspect.getsource(heal)
    assert 'PRAGMA' not in source.upper()
    statements=[]
    conn.set_trace_callback(statements.append)
    for _ in range(4):
        result=heal.heal_incomplete_settlements(conn,fetch_contract=lambda cid:None,log_cycle=lambda **kw:None,ja_logados=set())
    conn.set_trace_callback(None)
    assert result['sem_prova']==[555]
    assert not any('PRAGMA' in sql.upper() for sql in statements)
    row=conn.execute('SELECT state,settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=555').fetchone()
    expected=hashlib.sha256(f"heal:sem_prova|zumbi|555|lost|-1|{row[3]}".encode()).hexdigest()
    assert row==('settled','-1','lost',row[3],expected) and type(row[3]) is int and row[3]>0


def test_promocao_sem_prova_projeta_perda(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    from engine.risk.manager import RiskManager, RiskLimits
    _seed(conn,'zumbi','settled',2000,contract_id=555)
    for _ in range(4):
        heal_incomplete_settlements(conn,fetch_contract=lambda cid:None,log_cycle=lambda **kw:None,ja_logados=set())
    conn.execute('BEGIN IMMEDIATE')
    exposure=RiskManager(limits=RiskLimits(),intent_conn=conn,scope='eur').forex_intent_exposure(conn,pair_scopes={'frxEURUSD':'eur','frxGBPUSD':'gbp','frxUSDJPY':'jpy'},session_start_ms=1000,day_start_ms=1000)
    assert exposure['net_pnl_usd']=='-1'


def test_sem_prova_usa_ask_price_real(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'key', 'settled', 2000, contract_id=555, ask=2.35)
    for _ in range(4):
        result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: None,
            log_cycle=lambda **kw: None, ja_logados=set())
    row = conn.execute('SELECT state,settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=555').fetchone()
    expected = hashlib.sha256(f"heal:sem_prova|key|555|lost|-2.35|{row[3]}".encode()).hexdigest()
    assert row == ('settled', '-2.35', 'lost', row[3], expected)
    assert result['sem_prova'] == [555]


def test_sem_prova_prioriza_buy_price_real(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    conn.execute("INSERT INTO orders(id,decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(7,1,555,3.1,1700000000,900,'open')")
    _seed(conn, 'key', 'settled', 2000, contract_id=555, ask=2.35)
    conn.execute('UPDATE order_intents SET order_id=7 WHERE contract_id=555')
    for _ in range(4):
        result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: None,
            log_cycle=lambda **kw: None, ja_logados=set())
    row = conn.execute('SELECT state,settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=555').fetchone()
    expected = hashlib.sha256(f"heal:sem_prova|key|555|lost|-3.1|{row[3]}".encode()).hexdigest()
    assert row == ('settled', '-3.1', 'lost', row[3], expected)
    assert result['sem_prova'] == [555]


@pytest.mark.parametrize('bad_price', ['NaN', 0, -2.35])
def test_sem_prova_preco_invalido_permanece_pendente_sem_pragma(conn, bad_price):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'key', 'settled', 2000, contract_id=555, ask=bad_price)
    before = _line(conn)
    statements = []
    conn.set_trace_callback(statements.append)
    result = None
    for _ in range(4):
        result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: None,
            log_cycle=lambda **kw: None, ja_logados=set())
    conn.set_trace_callback(None)
    assert _line(conn) == before
    assert result['sem_prova'] == [] and result['pendentes'] == [555] and result['falhas'] == {555: 4}
    assert conn.execute("SELECT falhas FROM settle_heal_attempts WHERE contract_id='555'").fetchone() == (4,)
    assert not any('PRAGMA' in statement.upper() for statement in statements)


def _run_four_sem_prova_failures(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'key', 'settled', 2000, contract_id=555, ask=1)
    result = None
    for _ in range(4):
        result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: None,
            log_cycle=lambda **kw: None, ja_logados=set())
    return result, conn.execute('SELECT settle_profit,settle_digest,settle_epoch FROM order_intents WHERE contract_id=555').fetchone()


def test_sem_prova_stake_prioriza_ask_quando_sem_orders(conn):
    conn.execute('DROP TABLE orders')
    conn.execute("INSERT INTO contract_stake(contract_id,stake) VALUES(555,'2.35')")
    result, row = _run_four_sem_prova_failures(conn)
    expected = hashlib.sha256(f"heal:sem_prova|key|555|lost|-2.35|{row[2]}".encode()).hexdigest()
    assert row[:2] == ('-2.35', expected)
    assert result['sem_prova'] == [555]


def test_sem_prova_orders_buy_precede_contract_stake(conn):
    conn.execute("INSERT INTO orders(id,decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(7,1,555,2.35,1700000000,900,'open')")
    conn.execute("INSERT INTO contract_stake(contract_id,stake) VALUES(555,'2.0')")
    _seed(conn, 'key', 'settled', 2000, contract_id=555, ask=1)
    conn.execute('UPDATE order_intents SET order_id=7 WHERE contract_id=555')
    for _ in range(4):
        result = __import__('engine.application.forex_settlement_heal', fromlist=['heal_incomplete_settlements']).heal_incomplete_settlements(conn, fetch_contract=lambda cid: None, log_cycle=lambda **kw: None, ja_logados=set())
    row = _line(conn)
    assert row[0] == '-2.35'
    assert row[3] == hashlib.sha256(f"heal:sem_prova|key|555|lost|-2.35|{row[2]}".encode()).hexdigest()
    assert result['sem_prova'] == [555]


@pytest.mark.parametrize('stake,ask,expected', [('abc', 1, '-1'), ('0', 1, '-1'), ('-1', 1, '-1'), ('abc', 'NaN', None), ('0', 0, None), ('-1', -1, None)])
def test_sem_prova_stake_invalido_cai_para_ask_ou_fail_closed(conn, stake, ask, expected):
    conn.execute(f"INSERT INTO contract_stake(contract_id,stake) VALUES(555,{repr(stake)})")
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'key', 'settled', 2000, contract_id=555, ask=ask)
    before = _line(conn)
    for _ in range(4):
        result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: None, log_cycle=lambda **kw: None, ja_logados=set())
    if expected is None:
        assert _line(conn) == before
        assert result['sem_prova'] == [] and result['pendentes'] == [555]
    else:
        row = _line(conn)
        assert row[0] == expected and row[1] == 'lost'
        assert result['sem_prova'] == [555]


def test_contract_stake_float_usado_e_textos_invalidos_ignorados(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'key', 'settled', 2000, contract_id=555, ask=1)
    conn.execute('INSERT INTO contract_stake VALUES(555, ?)', (2.35,))
    assert conn.execute('SELECT typeof(stake), stake FROM contract_stake').fetchone() == ('text', '2.35')
    for _ in range(4):
        result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: None, log_cycle=lambda **kw: None, ja_logados=set())
    assert _line(conn)[0] == '-2.35' and result['sem_prova'] == [555], f'float persistido/resultado real: {_line(conn)!r}, {result!r}'
    for invalid in ('True', 'nan', '0', '-1'):
        conn.execute("UPDATE order_intents SET state='unknown', settle_profit=NULL, settle_status=NULL, settle_epoch=NULL, settle_digest=NULL WHERE contract_id=555")
        conn.execute('DELETE FROM contract_stake')
        conn.execute('INSERT INTO contract_stake VALUES(555, ?)', (invalid,))
        for _ in range(4):
            result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: None, log_cycle=lambda **kw: None, ja_logados=set())
        assert _line(conn)[0] == '-1' and result['sem_prova'] == [555], f'stake invalido={invalid!r}: {_line(conn)!r}, {result!r}'


def test_ultima_ms_usa_now_s_injetado(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'key', 'settled', 2000, contract_id=555)
    injected = 1700000000.123
    heal_incomplete_settlements(conn, fetch_contract=lambda cid: None, log_cycle=lambda **kw: None, ja_logados=set(), now_s=injected)
    assert conn.execute("SELECT ultima_ms FROM settle_heal_attempts WHERE contract_id='555'").fetchone() == (int(injected * 1000),)
