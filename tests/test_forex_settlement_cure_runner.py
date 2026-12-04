import ast
import asyncio
import time
from decimal import Decimal
from pathlib import Path

from test_invalid_settlement_cura import conn, _seed  # noqa: F401
CID = 555
ACCOUNT = 'dot-' + 'a' * 32


class FakeSession:
    def __init__(self, error=None): self.error = error
    async def _proposal_open_contract_message(self, cid):
        if self.error: raise self.error
        return None, 6


def _run(conn, session, *, logged=None, **kwargs):
    from engine.application.forex_settlement_cure import run_cure
    calls = kwargs.pop('calls', [])
    result = asyncio.run(run_cure(conn, session, account_ref_fn=lambda: ACCOUNT,
        stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: calls.append(kw),
        ja_logados=logged if logged is not None else set(), now_s=2000, **kwargs))
    return result, calls


def test_launch_nao_bloqueia_com_cura_lenta():
    from engine.application.forex_settlement_cure import CureRunner
    async def cure(): await asyncio.sleep(5)
    async def scenario():
        runner = CureRunner(cure)
        start = time.monotonic(); task = runner.launch(); elapsed = time.monotonic() - start
        async def compra():
            for _ in range(10): await asyncio.sleep(.01)
        start_buy = time.monotonic(); await compra(); buy_elapsed = time.monotonic() - start_buy
        assert elapsed < .05, f'launch elapsed real={elapsed!r}'
        assert buy_elapsed < .5, f'compra elapsed real={buy_elapsed!r}'
        task.cancel()
        try: await task
        except asyncio.CancelledError: pass
    asyncio.run(scenario())


def _run_fn():
    p = Path(__file__).resolve().parents[1] / 'scripts/aceite_1_live_demo.py'
    tree = ast.parse(p.read_text())
    return next(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == 'run')


def test_runner_so_lanca_depois_do_dispatch():
    run = _run_fn(); body = ast.get_source_segment((Path(__file__).resolve().parents[1] / 'scripts/aceite_1_live_demo.py').read_text(), run)
    dispatch = [n.lineno for n in ast.walk(run) if isinstance(n, ast.Await) and ast.unparse(n.value).startswith('kernel.dispatch_once')]
    launches = [n.lineno for n in ast.walk(run) if isinstance(n, ast.Call) and ast.unparse(n.func).endswith('.launch')]
    assert 'CureRunner(' in body, f'CureRunner ausente; linhas={launches!r}'
    assert dispatch and launches and launches[0] > dispatch[0], f'dispatch={dispatch!r}, launch={launches!r}'
    assert not any(isinstance(n, ast.Await) and ast.unparse(n.value).startswith('run_cure(') and n.lineno > dispatch[0] for n in ast.walk(run)), f'await run_cure apos dispatch linha={dispatch[0]}'


def test_boot_drain_chama_cura_antes_do_bloqueio():
    run = _run_fn()
    lines = (Path(__file__).resolve().parents[1] / 'scripts/aceite_1_live_demo.py').read_text().splitlines()
    drain = next(n.lineno for n in ast.walk(run) if isinstance(n, ast.Await) and ast.unparse(n.value).startswith('_drain_unsettled_contracts('))
    blocked = next(n.lineno for n in ast.walk(run) if isinstance(n, ast.Call) and ast.unparse(n.func) == '_drain_boot_bloqueado')
    cure = [n.lineno for n in ast.walk(run) if isinstance(n, ast.Await) and ast.unparse(n.value).startswith('run_cure(')]
    assert any(drain < line < blocked for line in cure), f'drain={drain}, cura={cure!r}, bloqueio={blocked}, trecho={lines[drain-1:blocked]!r}'


def test_cura_nao_usa_rede_nem_compra():
    p = (Path(__file__).resolve().parents[1] / 'engine/application/forex_settlement_cure.py').read_text()
    for forbidden in ('profit_table', 'buy(', 'proposal(', 'import requests'):
        assert forbidden not in p, f'termo proibido={forbidden!r}'
    assert 'wait_for' in p and 'timeout_s' in p, f'wait_for/timeout_s ausentes'


def test_falha_1_a_3_loga_uma_vez_por_contagem(conn):
    _seed(conn, 'failures', 'settled', 1000000, contract_id=CID)
    logged=set(); calls=[]
    from engine.application.forex_settlement_cure import run_cure
    results=[]
    for _ in range(4):
        asyncio.run(run_cure(conn, FakeSession(error=RuntimeError('leitura_desconhecida')), account_ref_fn=lambda: ACCOUNT,
            stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: calls.append(kw), ja_logados=logged, now_s=2000))
    expected=[{'gate_reason':'invalid_settlement_cura_falha','contract_id':CID,'falhas':n} for n in (1,2,3)]
    expected.append({'gate_reason':'invalid_settlement_sem_prova','contract_id':CID})
    assert calls == expected, f'chamadas reais={calls!r}'
    row=conn.execute('SELECT state,settle_status,settle_profit FROM order_intents WHERE contract_id=?',(CID,)).fetchone()
    assert row == ('settled','lost','-1'), f'estado gravado real={row!r}'


def test_dedup_nao_repete_log_com_mesmo_ja_logados(conn):
    _seed(conn, 'dedup', 'settled', 1000000, contract_id=CID)
    from engine.application.forex_settlement_cure import run_cure
    calls=[]; logged=set()
    asyncio.run(run_cure(conn, FakeSession(error=RuntimeError('leitura_desconhecida')), account_ref_fn=lambda: ACCOUNT,
        stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: calls.append(kw), ja_logados=logged, now_s=2000))
    dedup=('cura_falha',CID,1)
    logged.add(dedup)
    asyncio.run(run_cure(conn, FakeSession(error=RuntimeError('leitura_desconhecida')), account_ref_fn=lambda: ACCOUNT,
        stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: calls.append(kw), ja_logados=logged, now_s=2000))
    failure_calls=[call for call in calls if call.get('gate_reason') == 'invalid_settlement_cura_falha']
    assert [call for call in failure_calls if call.get('falhas') == 1] == [{'gate_reason':'invalid_settlement_cura_falha','contract_id':CID,'falhas':1}], f'chamadas reais={calls!r}'


def test_segundo_launch_com_cura_rodando_pula():
    from engine.application.forex_settlement_cure import CureRunner
    started = 0
    async def cure():
        nonlocal started
        started += 1
        await asyncio.sleep(5)
    async def scenario():
        runner = CureRunner(cure)
        t1 = runner.launch()
        await asyncio.sleep(0)
        t2 = runner.launch()
        assert t2 is None, f't2 real={t2!r}'
        assert runner.skipped == 1, f'skipped real={runner.skipped!r}'
        assert started == 1, f'started real={started!r}'
        t1.cancel()
        try: await t1
        except asyncio.CancelledError: pass
    asyncio.run(scenario())


def test_acumulo_n_bordas_lentas_no_max_1_viva():
    from engine.application.forex_settlement_cure import CureRunner
    started = 0
    ativas = 0
    max_ativas = 0
    async def cure():
        nonlocal started, ativas, max_ativas
        started += 1
        ativas += 1
        max_ativas = max(max_ativas, ativas)
        try: await asyncio.sleep(5)
        finally: ativas -= 1
    async def scenario():
        runner = CureRunner(cure)
        first = None
        for _ in range(6):
            task = runner.launch()
            if first is None: first = task
            await asyncio.sleep(.01)
        assert max_ativas == 1, f'max_ativas real={max_ativas!r}'
        assert started == 1, f'started real={started!r}'
        assert runner.skipped == 5, f'skipped real={runner.skipped!r}'
        first.cancel()
        try: await first
        except asyncio.CancelledError: pass
    asyncio.run(scenario())


def test_chamada_do_runner_usa_timeout_s_2():
    p = Path(__file__).resolve().parents[1] / 'scripts/aceite_1_live_demo.py'
    tree = ast.parse(p.read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func).endswith('run_cure')]
    details = [(n.lineno, [(kw.arg, ast.dump(kw.value)) for kw in n.keywords]) for n in calls]
    assert calls, f'chamadas run_cure reais={details!r}'
    assert all(any(kw.arg == 'timeout_s' and isinstance(kw.value, ast.Constant) and kw.value.value == 2.0 for kw in n.keywords) for n in calls), f'linhas e keywords reais={details!r}'


def test_sem_preco_loga_e_fica_pendente(conn):
    _seed(conn, 'no-price', 'settled', 1000000, contract_id=CID)
    conn.execute("UPDATE order_intents SET ask_price='ruim' WHERE contract_id=?", (CID,))
    calls=[]; from engine.application.forex_settlement_cure import run_cure
    result=None
    for _ in range(4):
        result=asyncio.run(run_cure(conn, FakeSession(error=RuntimeError('leitura_desconhecida')), account_ref_fn=lambda: ACCOUNT,
            stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: calls.append(kw), ja_logados=set(), now_s=2000))
    assert result['sem_preco'] == [CID] and result['pendentes'] == [CID], f'resultado real={result!r}'
    expected=[{'gate_reason':'invalid_settlement_cura_falha','contract_id':CID,'falhas':n} for n in (1,2,3)]
    expected.append({'gate_reason':'invalid_settlement_sem_preco','contract_id':CID})
    assert calls == expected, f'resultado real={result!r}, chamadas={calls!r}'


def test_cura_com_timeout_nao_passa_de_timeout_s(conn):
    _seed(conn, 'slow', 'settled', 1000000, contract_id=CID)
    from engine.application.forex_settlement_cure import run_cure
    class Slow:
        async def _proposal_open_contract_message(self, cid): await asyncio.sleep(5)
    start=time.monotonic()
    result=asyncio.run(run_cure(conn, Slow(), account_ref_fn=lambda: ACCOUNT, stake_kw_fn=lambda cid: Decimal('1'),
        log_cycle=lambda **kw: None, ja_logados=set(), now_s=2000, timeout_s=.2))
    elapsed=time.monotonic()-start
    assert elapsed < 1, f'elapsed real={elapsed!r}'
    assert CID in result['pendentes'], f'resultado real={result!r}'
    assert result.get('falhas', {}) == {}, f'resultado real={result!r}'
    table_exists = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='settle_heal_attempts'").fetchone()
    attempts = conn.execute('SELECT COUNT(*) FROM settle_heal_attempts').fetchone()[0] if table_exists else None
    assert attempts in (None, 0), f'settle_heal_attempts real={attempts!r}; tabela_existente={bool(table_exists)!r}'


def test_varias_pendencias_lentas_nao_acumulam_tasks(conn):
    from engine.application.forex_settlement_cure import CureRunner, run_cure
    for contract_id in (555, 556, 557):
        _seed(conn, f'a-{contract_id}', 'settled', 1000000, contract_id=contract_id)

    em_voo = 0
    max_em_voo = 0
    tasks_vivas = 0
    max_tasks_vivas = 0

    class Slow:
        async def _proposal_open_contract_message(self, cid):
            nonlocal em_voo, max_em_voo
            em_voo += 1
            max_em_voo = max(max_em_voo, em_voo)
            try:
                await asyncio.sleep(5)
                return None, 6
            finally:
                em_voo -= 1

    async def cure():
        nonlocal tasks_vivas, max_tasks_vivas
        tasks_vivas += 1
        max_tasks_vivas = max(max_tasks_vivas, tasks_vivas)
        try:
            await run_cure(conn, Slow(), account_ref_fn=lambda: ACCOUNT,
                stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: None,
                ja_logados=set(), now_s=2000, timeout_s=0.2)
        finally:
            tasks_vivas -= 1

    async def scenario():
        runner = CureRunner(cure)
        start = time.monotonic()
        for _ in range(8):
            runner.launch()
            await asyncio.sleep(0.1)
        assert runner.task is not None, f'task real={runner.task!r}'
        await asyncio.wait_for(runner.task, timeout=3)
        elapsed = time.monotonic() - start
        assert max_tasks_vivas == 1, f'max_tasks_vivas real={max_tasks_vivas!r}'
        assert max_em_voo == 1, f'max_em_voo real={max_em_voo!r}'
        assert runner.skipped >= 1, f'skipped real={runner.skipped!r}'
        assert 0.5 < elapsed < 2.0, f'duracao total real={elapsed!r}'

    asyncio.run(scenario())


def test_run_cure_respeita_teto_total_com_varios_pendentes_lentos(conn):
    from engine.application.forex_settlement_cure import run_cure
    contract_ids = (555, 556, 557, 558)
    for contract_id in contract_ids:
        _seed(conn, f'teto-total-{contract_id}', 'settled', 1000000, contract_id=contract_id)

    class Slow:
        async def _proposal_open_contract_message(self, cid):
            await asyncio.sleep(5)
            return None, 6

    start = time.monotonic()
    result = asyncio.run(run_cure(conn, Slow(), account_ref_fn=lambda: ACCOUNT,
        stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: None,
        ja_logados=set(), now_s=2000, timeout_s=0.5, total_timeout_s=0.6))
    elapsed = time.monotonic() - start
    assert elapsed < 1.3, f'duracao real={elapsed!r}'
    falhas = result.get('falhas', {})
    assert len(falhas) <= 2 and all(count == 1 for count in falhas.values()), f'falhas reais={falhas!r}'
    assert set(contract_ids) <= set(result['pendentes']), f'pendentes reais={result["pendentes"]!r}'
    assert not set(contract_ids) & set(result['curados']), f'curados reais={result["curados"]!r}'
    for contract_id in set(contract_ids) - set(falhas):
        row = conn.execute('SELECT settle_status FROM order_intents WHERE contract_id=?', (contract_id,)).fetchone()
        assert row == (None,), f'contract_id={contract_id!r}, settle_status real={row!r}'


def test_boot_chamada_do_runner_tem_teto_total_ast():
    run = _run_fn()
    drain = next(n.lineno for n in ast.walk(run)
                 if isinstance(n, ast.Await) and ast.unparse(n.value).startswith('_drain_unsettled_contracts('))
    blocked = next(n.lineno for n in ast.walk(run)
                   if isinstance(n, ast.Call) and ast.unparse(n.func) == '_drain_boot_bloqueado')
    calls = [n for n in ast.walk(run) if isinstance(n, ast.Await)
             and ast.unparse(n.value).startswith('run_cure(') and drain < n.lineno < blocked]
    details = [(n.lineno, [(kw.arg, ast.dump(kw.value)) for kw in n.value.keywords]) for n in calls]
    assert calls, f'run_cure entre drain={drain} e bloqueio={blocked}: linhas e keywords reais={details!r}'
    assert all(any(kw.arg == 'total_timeout_s' and isinstance(kw.value, ast.Constant)
                   and isinstance(kw.value.value, (int, float)) and not isinstance(kw.value.value, bool)
                   and 0 < kw.value.value <= 3.0 for kw in n.value.keywords) for n in calls), \
        f'linhas e keywords reais={details!r}'


def test_run_cure_todos_nao_vencidos_nao_usa_rede_nem_cria_tabela(conn):
    _seed(conn, 'not-due-555', 'settled', 1000000, contract_id=555)
    _seed(conn, 'not-due-556', 'settled', 1000000, contract_id=556)
    before = conn.execute('SELECT * FROM order_intents ORDER BY contract_id').fetchall()

    class NoNetwork:
        async def _proposal_open_contract_message(self, cid):
            raise AssertionError('rede proibida')

    from engine.application.forex_settlement_cure import run_cure
    result = asyncio.run(run_cure(conn, NoNetwork(), account_ref_fn=lambda: ACCOUNT,
        stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: None,
        ja_logados=set(), now_s=1000))
    after = conn.execute('SELECT * FROM order_intents ORDER BY contract_id').fetchall()
    exists = conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='settle_heal_attempts'").fetchone()[0]
    assert result == {'curados': [], 'pendentes': [555, 556], 'sem_prova': []}, f'resultado real={result!r}'
    assert exists == 0, f'tabela settle_heal_attempts existe; count real={exists!r}'
    assert before == after, f'linhas antes reais={before!r}; depois={after!r}'


def test_run_cure_mistura_vencido_e_nao_vencido_so_busca_o_vencido(conn):
    _seed(conn, 'due-555', 'settled', 1000000, contract_id=555)
    _seed(conn, 'not-due-556', 'settled', 1900000, contract_id=556)
    from test_forex_settlement_cure import _poc

    class OneDue:
        def __init__(self): self.cids = []
        async def _proposal_open_contract_message(self, cid):
            self.cids.append(cid)
            return _poc(cid=cid), 6

    session = OneDue()
    from engine.application.forex_settlement_cure import run_cure
    result = asyncio.run(run_cure(conn, session, account_ref_fn=lambda: ACCOUNT,
        stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: None,
        ja_logados=set(), now_s=2000))
    row = conn.execute('SELECT * FROM order_intents WHERE contract_id=556').fetchone()
    assert session.cids == [555], f'cids consultados reais={session.cids!r}'
    assert 555 in result['curados'], f'curados reais={result!r}'
    assert 556 in result['pendentes'] and 556 not in result.get('falhas', {}), f'resultado real={result!r}'
    assert row is not None and row[0] is not None, f'linha 556 real={row!r}'


def test_runner_passa_relogio_injetado_ast():
    run = _run_fn()
    calls = [n for n in ast.walk(run) if isinstance(n, ast.Call) and ast.unparse(n.func).endswith('run_cure')]
    details = [(n.lineno, [kw.arg for kw in n.keywords]) for n in calls]
    assert calls, f'chamadas reais={details!r}'
    assert all(any(kw.arg == 'now_s' for kw in n.keywords) for n in calls), f'linhas e keywords reais={details!r}'


def test_regra_nao_vencido_bate_com_o_parser_no_limite(conn):
    import json
    import pytest
    from engine.application.forex_settlement_cure import run_cure
    from engine.data.deriv_demo_reconciliation import parse_demo_poc_settlement
    from test_forex_settlement_cure import _poc

    _seed(conn, 'limite-900s', 'settled', 1000000, contract_id=CID)

    class Registra:
        def __init__(self): self.consultas = []
        async def _proposal_open_contract_message(self, cid):
            self.consultas.append(cid)
            return _poc(cid=cid), 6

    session = Registra()
    args = dict(account_ref_fn=lambda: ACCOUNT, stake_kw_fn=lambda cid: Decimal('1'),
        log_cycle=lambda **kw: None, ja_logados=set())
    before = asyncio.run(run_cure(conn, session, now_s=1899.999, **args))
    assert before['pendentes'] == [CID], f'pendentes reais antes do limite={before["pendentes"]!r}'
    assert session.consultas == [], f'consultas reais antes do limite={session.consultas!r}'
    after = asyncio.run(run_cure(conn, session, now_s=1900, **args))
    assert session.consultas == [CID], f'consultas reais no limite={session.consultas!r}'

    parser_args = dict(request_id=6, contract_id=CID, account_ref=ACCOUNT,
        reserved_ms=1000000, stake=Decimal('1'))
    with pytest.raises(ValueError, match='^settlement_not_due$'):
        parse_demo_poc_settlement(_poc(cid=CID), observed_ms=1899999, **parser_args)
    poc_terminal = json.loads(_poc(cid=CID))
    parse_demo_poc_settlement(json.dumps(poc_terminal), observed_ms=1900000, **parser_args)


def test_contrato_em_voo_nunca_e_consultado_no_boot_nem_no_launch(conn):
    from test_forex_settlement_cure import _poc
    from engine.application.forex_settlement_cure import CureRunner, run_cure

    class Registra:
        def __init__(self): self.consultas = []
        async def _proposal_open_contract_message(self, cid):
            self.consultas.append(cid)
            if cid != 555:
                raise AssertionError('em voo consultado')
            return _poc(cid=cid), 6

    def seed_pair(db, suffix):
        _seed(db, f'zumbi-{suffix}', 'settled', 1000000, contract_id=555)
        _seed(db, f'em-voo-{suffix}', 'bought', 1990000, contract_id=556)

    async def cure(db, session):
        return await run_cure(db, session, account_ref_fn=lambda: ACCOUNT,
            stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: None,
            ja_logados=set(), now_s=2000, timeout_s=2.0)

    seed_pair(conn, 'boot')
    boot = Registra()
    asyncio.run(cure(conn, boot))
    assert boot.consultas == [555], f'consultas reais no BOOT={boot.consultas!r}'
    row = conn.execute('SELECT * FROM order_intents WHERE contract_id=556').fetchone()
    assert row is not None and row[0] == 'em-voo-boot', f'linha 556 real no BOOT={row!r}'

    import sqlite3
    launch_conn = sqlite3.connect(':memory:', isolation_level=None)
    from pathlib import Path as _Path
    launch_conn.executescript(_Path('engine/storage/schema.sql').read_text())
    launch_conn.executescript(_Path('engine/storage/schema_intents.sql').read_text())
    launch_conn.execute('CREATE TABLE contract_stake(contract_id INTEGER PRIMARY KEY,stake TEXT NOT NULL)')
    seed_pair(launch_conn, 'launch')
    launched = Registra()

    async def scenario():
        runner = CureRunner(lambda: cure(launch_conn, launched))
        task = runner.launch()
        assert task is not None, f'task real launch={task!r}'
        await task

    asyncio.run(scenario())
    assert launched.consultas == [555], f'consultas reais no LAUNCH={launched.consultas!r}'
    row = launch_conn.execute('SELECT * FROM order_intents WHERE contract_id=556').fetchone()
    assert row is not None and row[0] == 'em-voo-launch', f'linha 556 real no LAUNCH={row!r}'
    launch_conn.close()


def test_boot_cura_lenta_cinco_segundos_nao_passa_do_teto_do_boot_ast(conn):
    run = _run_fn()
    source = (Path(__file__).resolve().parents[1] / 'scripts/aceite_1_live_demo.py').read_text()
    drain = next(n.lineno for n in ast.walk(run) if isinstance(n, ast.Await) and ast.unparse(n.value).startswith('_drain_unsettled_contracts('))
    blocked = next(n.lineno for n in ast.walk(run) if isinstance(n, ast.Call) and ast.unparse(n.func) == '_drain_boot_bloqueado')
    calls = [n.value for n in ast.walk(run) if isinstance(n, ast.Await) and ast.unparse(n.value).startswith('run_cure(') and drain < n.lineno < blocked]
    details = [(ast.unparse(n), [(kw.arg, ast.unparse(kw.value)) for kw in n.keywords]) for n in calls]
    assert calls, f'run_cure ausente no trecho boot; chamadas reais={details!r}'
    call = calls[0]
    keyword_values = {kw.arg: kw.value for kw in call.keywords}
    assert isinstance(keyword_values.get('total_timeout_s'), ast.Constant), f'total_timeout_s real={details!r}'
    assert isinstance(keyword_values.get('timeout_s'), ast.Constant), f'timeout_s real={details!r}'
    ceil = keyword_values['total_timeout_s'].value
    timeout = keyword_values['timeout_s'].value
    assert type(ceil) in (int, float) and type(timeout) in (int, float), f'constantes reais={details!r}'

    for cid in (555, 556, 557):
        _seed(conn, f'boot-lento-{cid}', 'settled', 1000000, contract_id=cid)
    class Slow5:
        async def _proposal_open_contract_message(self, cid):
            await asyncio.sleep(5)
            return None, 6
    start = time.monotonic()
    asyncio.run(__import__('engine.application.forex_settlement_cure', fromlist=['run_cure']).run_cure(
        conn, Slow5(), account_ref_fn=lambda: ACCOUNT, stake_kw_fn=lambda cid: Decimal('1'),
        log_cycle=lambda **kw: None, ja_logados=set(), now_s=2000,
        timeout_s=timeout, total_timeout_s=ceil))
    elapsed = time.monotonic() - start
    assert elapsed <= ceil + 0.5, f'tempo real={elapsed!r}s, CEIL real={ceil!r}s'
