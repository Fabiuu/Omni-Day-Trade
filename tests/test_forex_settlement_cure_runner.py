import ast
import asyncio
import time
from decimal import Decimal
from pathlib import Path

from test_invalid_settlement_cura import conn, _seed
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
        asyncio.run(run_cure(conn, FakeSession(error=TimeoutError()), account_ref_fn=lambda: ACCOUNT,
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
    asyncio.run(run_cure(conn, FakeSession(error=TimeoutError()), account_ref_fn=lambda: ACCOUNT,
        stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: calls.append(kw), ja_logados=logged, now_s=2000))
    dedup=('cura_falha',CID,1)
    logged.add(dedup)
    asyncio.run(run_cure(conn, FakeSession(error=TimeoutError()), account_ref_fn=lambda: ACCOUNT,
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
        result=asyncio.run(run_cure(conn, FakeSession(error=TimeoutError()), account_ref_fn=lambda: ACCOUNT,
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
    assert result.get('falhas', {}).get(CID) == 1, f'resultado real={result!r}'
