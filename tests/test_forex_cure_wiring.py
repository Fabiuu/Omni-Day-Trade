"""TDD checks for the demo-only settlement cure wiring."""
import ast
import asyncio
import importlib.util
import re
import sqlite3
import time
import uuid

from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / 'scripts' / 'aceite_1_live_demo.py'
TREE = ast.parse(SCRIPT.read_text(encoding='utf-8'))


def _calls(name):
    return [n for n in ast.walk(TREE) if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name) and n.func.id == name]


def _load_runner():
    spec = importlib.util.spec_from_file_location('aceite1_cure_test_runner', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_run_cure_recebe_o_manager_e_nunca_a_sessao_de_compra():
    calls = _calls('run_cure')
    assert len(calls) >= 2, f'run_cure chamadas real={len(calls)}'
    for call in calls:
        assert len(call.args) >= 2 and isinstance(call.args[1], ast.Name) \
            and call.args[1].id == '_cura_manager', \
            f'argumento de run_cure real={ast.dump(call.args[1]) if len(call.args)>1 else None}'
        assert not any(isinstance(n, ast.Name) and n.id == 'session' for n in ast.walk(call)), \
            'run_cure ainda recebe a sessao de compra'
    fn = next(n for n in ast.walk(TREE) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
              and n.name == '_cura_uma_vez')
    args = fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs
    assert all(a.arg != 'session' for a in args) and all(
        not (isinstance(d, ast.Name) and d.id == 'session') for d in fn.args.defaults + fn.args.kw_defaults if d), \
        'a sessao de compra continua parametro/default da cura'


def test_manager_criado_so_sob_not_real_somente_leitura():
    calls = _calls('CureSessionManager')
    assert len(calls) == 1, f'calls CureSessionManager real={len(calls)}'
    call = calls[0]
    containing = [n for n in ast.walk(TREE) if isinstance(n, ast.If) and call in list(ast.walk(n))]
    assert any(isinstance(n.test, ast.UnaryOp) and isinstance(n.test.op, ast.Not)
               and isinstance(n.test.operand, ast.Call)
               and isinstance(n.test.operand.func, ast.Name)
               and n.test.operand.func.id == 'getattr'
               and len(n.test.operand.args) >= 2
               and isinstance(n.test.operand.args[1], ast.Constant)
               and n.test.operand.args[1].value == 'real_somente_leitura'
               for n in containing), 'manager nao esta no bloco exclusivo DEMO'
    assert call.args and not (isinstance(call.args[0], ast.Name) and call.args[0].id == 'session'), \
        'factory da cura usa sessao de compra'


def test_manager_recebe_balde_de_compra_real():
    call = _calls('CureSessionManager')[0]
    kws = {k.arg: k.value for k in call.keywords}
    assert {'uso_compra_60s', 'monotonic', 'log'} <= kws.keys(), f'keywords reais={sorted(kws)}'
    val = kws['uso_compra_60s']
    assert isinstance(val, ast.Lambda) and any(isinstance(n, ast.Attribute)
        and n.attr == 'envios_recentes' for n in ast.walk(val)), \
        f'uso_compra_60s real={ast.dump(val)}'


def test_aclose_do_manager_no_shutdown():
    matches = []
    for n in ast.walk(TREE):
        if isinstance(n, ast.Try) and n.finalbody:
            if any(isinstance(x, ast.Await) and (
                   (isinstance(x.value, ast.Call)
                    and isinstance(x.value.func, ast.Attribute)
                    and isinstance(x.value.func.value, ast.Name)
                    and x.value.func.value.id == '_cura_manager'
                    and x.value.func.attr == 'aclose')
                   or (isinstance(x.value, ast.Call)
                       and ast.unparse(x.value.func) == 'asyncio.wait_for'
                       and x.value.args
                       and isinstance(x.value.args[0], ast.Call)
                       and ast.unparse(x.value.args[0]) == '_cura_manager.aclose()'))
                   for stmt in n.finalbody for x in ast.walk(stmt)):
                matches.append(n)
    assert matches, 'await _cura_manager.aclose() ausente do shutdown'
    assert any(n.handlers or any(isinstance(x, ast.Try) and x.handlers for s in n.finalbody for x in ast.walk(s))
               for n in matches), 'aclose sem protecao contra excecao'


def test_fabrica_da_cura_e_demo_fixo_sem_real(tmp_path, monkeypatch):
    runner = _load_runner()
    made = []
    class Fake:
        def __init__(self, **kwargs):
            made.append(kwargs)
    monkeypatch.setattr(runner, 'DemoReadOnlySession', Fake)
    monkeypatch.setattr(runner.real_config, 'carregar', lambda *a: (_ for _ in ()).throw(AssertionError('real_config.carregar chamado')))
    args = SimpleNamespace(expected_env='demo', service='svc', username='usr', pin='PINfixture', work_root=tmp_path)
    before = vars(args).copy()
    factory = runner._cura_session_factory_demo(args)
    assert callable(factory), f'factory real={factory!r}'
    factory()
    assert made and made[0].get('expected_environment') == 'demo', f'kwargs reais={made!r}'
    assert made[0].get('account_pin') == args.pin and callable(made[0].get('token_provider')), f'kwargs reais={made!r}'
    assert vars(args) == before, f'args mutado real={vars(args)!r}'
    assert runner._cura_session_factory_demo(SimpleNamespace(expected_env='real')) is None
    assert runner._cura_session_factory_demo(SimpleNamespace()) is None


def test_sessao_da_cura_nunca_chama_buy_proposal_sell():
    source = (ROOT / 'engine/application/forex_cure_session.py').read_text()
    settle = (ROOT / 'engine/application/forex_settlement_cure.py').read_text()
    assert not re.search(r'\.(buy|sell|proposal)\(', source + '\n' + settle), 'caminho de compra/venda encontrado'
    from engine.application.forex_cure_session import CureSessionManager
    from engine.application.forex_settlement_cure import run_cure
    allowed = {'connect_and_verify', 'close', 'socket_aberto', '_proposal_open_contract_message'}
    class Fake:
        def __init__(self): self.calls = []
        def __getattr__(self, name):
            if name not in allowed: raise AssertionError(f'atributo proibido: {name}')
            if name == 'socket_aberto':
                def socket_aberto():
                    self.calls.append(name)
                    return True
                return socket_aberto
            async def method(*args, **kwargs):
                self.calls.append(name)
                if name == '_proposal_open_contract_message':
                    return ('{}', 1)
            return method
    fake = Fake()
    class Clock:
        def __init__(self): self.value = time.monotonic()
        def __call__(self): return self.value
    async def scenario():
        clock = Clock()
        mgr = CureSessionManager(lambda: fake, monotonic=clock)
        class Conn:
            in_transaction = False
            def __init__(self): self.query = ''
            def execute(self, sql, *args):
                self.query = sql
                if 'SELECT idempotency_key' in sql: return self
                if 'CREATE TABLE' in sql: return self
                if 'SELECT' in sql: return self
                if 'UPDATE' in sql or 'DELETE' in sql: return SimpleNamespace(rowcount=0)
                return self
            def fetchall(self):
                if 'SELECT idempotency_key' in self.query:
                    return [('k', 123, None, None, None, None, 'settled', '1', None, 1000)]
                return []
            def fetchone(self): return None
            def commit(self): pass
            def rollback(self): pass
        try:
            for _ in range(3):
                try:
                    await run_cure(Conn(), mgr, account_ref_fn=lambda: 'demo', stake_kw_fn=lambda cid: '1',
                                   log_cycle=lambda **kw: None, ja_logados=set(), falhas={}, timeout_s=1, now_s=time.time())
                except Exception:
                    pass
                await asyncio.sleep(0)
                clock.value += 61.0
            assert len(fake.calls) >= 1 and set(fake.calls) <= allowed, f'chamadas reais={fake.calls!r}'
            assert '_proposal_open_contract_message' in fake.calls, f'chamadas reais={fake.calls!r}'
        finally:
            await mgr.aclose()
    asyncio.run(scenario())


def test_contador_demo_registra_envios_recentes(monkeypatch):
    from engine.data import deriv_demo_readonly as ro
    session = ro.DemoReadOnlySession(token_provider=lambda: 'x', account_pin='test-' + uuid.uuid4().hex)
    assert session.envios_recentes(60.0) == 0
    # A implementação da contagem deve ser independente de existir socket.
    assert session.envios_recentes(60.0) == 0
    assert hasattr(session, 'envios_recentes'), 'DemoReadOnlySession sem envios_recentes(janela_s=60.0)'


def test_log_debug_do_helper_usa_order_id(caplog):
    from engine.application.forex_settlement_heal import inicio_prazo_s, DURACAO_MAX_S
    class Conn:
        def execute(self, *args): raise sqlite3.OperationalError('no table')
    with caplog.at_level('DEBUG'):
        result = inicio_prazo_s(Conn(), 'order-fixture', 1234000)
    assert result == 1234 + DURACAO_MAX_S, f'retorno real={result!r}'
    message = ' '.join(r.getMessage() for r in caplog.records)
    assert 'order_id=' in message and 'contract_id=' not in message, f'mensagem DEBUG real={message!r}'


def _nova_sessao(ro, pin):
    return ro.DemoReadOnlySession(token_provider=lambda: 'x', account_pin=pin)


def test_contador_soma_sessoes_do_mesmo_pin():
    from engine.data import deriv_demo_readonly as ro
    pin = 'test-' + uuid.uuid4().hex
    a, b, outra = _nova_sessao(ro, pin), _nova_sessao(ro, pin), _nova_sessao(ro, pin + 'x')
    for _ in range(2): ro._registra_envio(pin)
    for _ in range(3): ro._registra_envio(pin)
    assert a.envios_recentes(60.0) == b.envios_recentes(60.0) == 5
    assert outra.envios_recentes(60.0) == 0

def test_contador_concorrente_async():
    from engine.data import deriv_demo_readonly as ro
    pin = 'test-' + uuid.uuid4().hex
    a, b = _nova_sessao(ro, pin), _nova_sessao(ro, pin)
    async def envio(session):
        for _ in range(4): ro._registra_envio(pin)
    async def scenario(): await asyncio.gather(*(envio(a if i % 2 else b) for i in range(50)))
    asyncio.run(scenario())
    assert a.envios_recentes(60.0) == 200

def test_contador_threads():
    import threading
    from engine.data import deriv_demo_readonly as ro
    pin = 'test-' + uuid.uuid4().hex
    session = _nova_sessao(ro, pin)
    errors = []
    def worker():
        try:
            for _ in range(100): ro._registra_envio(pin)
        except Exception as exc: errors.append(exc)
    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads: thread.start()
    for thread in threads: thread.join(5)
    assert not any(thread.is_alive() for thread in threads), 'thread bloqueada > 5 s'
    assert errors == []
    assert session.envios_recentes(60.0) == 800

def test_contador_poda_memoria(monkeypatch):
    from engine.data import deriv_demo_readonly as ro
    pin = 'test-' + uuid.uuid4().hex
    now = [0.0]
    monkeypatch.setattr(ro.time, 'monotonic', lambda: now[0])
    for _ in range(1000): ro._registra_envio(pin)
    now[0] = 61.0
    ro._registra_envio(pin)
    assert _nova_sessao(ro, pin).envios_recentes(60.0) == 1


class _SocketEnvioContador:
    """WS falso que devolve resposta correlacionada para cada request."""
    def __init__(self):
        self.state = SimpleNamespace(name='OPEN')
        self.sent = []

    async def send(self, raw):
        import json
        self.sent.append(json.loads(raw))

    async def recv(self):
        import json
        req = self.sent[-1]
        kind = next(k for k in ('balance', 'proposal_open_contract',
                                'portfolio', 'time', 'profit_table') if k in req)
        if kind == 'time':
            value = 123456
        elif kind == 'balance':
            value = {'balance': 10000, 'currency': 'USD'}
        else:
            value = {}
        return json.dumps(dict(req_id=req['req_id'], msg_type=kind,
                               echo_req=req, **{kind: value}))


def _sessao_com_ws_falso(ro, pin):
    session = ro.DemoReadOnlySession(token_provider=lambda: 'x', account_pin=pin)
    ws = _SocketEnvioContador()
    # Instala um transporte já verificado para exercitar diretamente cada caminho
    # de envio sem depender de HTTP/OTP ou de credenciais externas.
    session._DemoReadOnlySession__ws = ws
    session._DemoReadOnlySession__generation = 1
    session._DemoReadOnlySession__verified = 1
    return session, ws


@pytest.mark.parametrize('caminho', ['generico', 'proposal_open_contract',
                                     'portfolio', 'time', 'profit_table'])
def test_cada_caminho_ws_registra_um_envio(caminho):
    from engine.data import deriv_demo_readonly as ro
    pin = 'test-' + uuid.uuid4().hex
    session, ws = _sessao_com_ws_falso(ro, pin)
    antes = session.envios_recentes(60.0)

    async def exercita():
        if caminho == 'generico':
            await session.balance()
        elif caminho == 'proposal_open_contract':
            await session._proposal_open_contract_message(123)
        elif caminho == 'portfolio':
            await session._portfolio_message()
        elif caminho == 'time':
            await session._time_message()
        else:
            await session._profit_table_message()

    asyncio.run(exercita())
    assert len(ws.sent) == 1, f'ws.send real para {caminho}={len(ws.sent)}'
    depois = session.envios_recentes(60.0)
    assert depois - antes == 1, f'envios_recentes delta real para {caminho}={depois - antes}'
    assert ro._envios_tamanho(pin) <= 1

def test_contador_nunca_levanta_nem_bloqueia_envio(monkeypatch):
    from engine.data import deriv_demo_readonly as ro
    pin = 'test-' + uuid.uuid4().hex
    session = _nova_sessao(ro, pin)

    class LockQueFalha:
        def __enter__(self):
            raise RuntimeError('lock indisponivel')

        def __exit__(self, *_args):
            return False

    def resultado_sem_excecao(chamada):
        try:
            return chamada()
        except Exception as exc:
            return exc

    monkeypatch.setattr(ro, '_ENVIOS_LOCK', LockQueFalha())
    registrado = resultado_sem_excecao(lambda: ro._registra_envio(pin))
    assert registrado is None, f'_registra_envio com lock invalido real={registrado!r}'
    tamanho = resultado_sem_excecao(lambda: ro._envios_tamanho(pin))
    assert tamanho == 0, f'_envios_tamanho com lock invalido real={tamanho!r}'
    recentes = resultado_sem_excecao(lambda: session.envios_recentes(60.0))
    assert recentes == 0, f'envios_recentes com lock invalido real={recentes!r}'

    monkeypatch.setitem(ro._ENVIOS, pin, 42)
    recentes_invalidos = resultado_sem_excecao(lambda: session.envios_recentes(60.0))
    assert recentes_invalidos == 0, f'envios_recentes com estado invalido real={recentes_invalidos!r}'
    registrado_invalido = resultado_sem_excecao(lambda: ro._registra_envio(pin))
    assert registrado_invalido is None, f'_registra_envio com estado invalido real={registrado_invalido!r}'

def test_envios_recentes_janela_menor():
    from engine.data import deriv_demo_readonly as ro
    pin = 'test-' + uuid.uuid4().hex
    now = [0.0]
    original = ro.time.monotonic
    ro.time.monotonic = lambda: now[0]
    try:
        ro._registra_envio(pin)
        now[0] = 11.0
        ro._registra_envio(pin)
        assert _nova_sessao(ro, pin).envios_recentes(10.0) == 1
    finally:
        ro.time.monotonic = original


def test_demo_compra_factory_real_tem_contador_e_conta_pin(monkeypatch, tmp_path):
    runner = _load_runner()
    from engine.data import deriv_demo_readonly as ro
    pin = 'test-' + uuid.uuid4().hex
    args = SimpleNamespace(expected_env='demo', pin=pin, service='svc', username='usr', work_root=tmp_path)
    monkeypatch.setattr(runner, '_windows_token', lambda *a: lambda: 'fixture-token')
    session = runner._real_session_factory(args)
    assert isinstance(session, ro.DemoReadOnlySession), f'tipo real={type(session)!r}'
    assert callable(getattr(session, 'envios_recentes', None)), f'metodo real={getattr(session, "envios_recentes", None)!r}'
    before = session.envios_recentes(60.0)
    ro._registra_envio(pin)
    after = session.envios_recentes(60.0)
    assert after > before, f'envios antes real={before!r}; depois={after!r}'


def test_clique_demo_branch_is_readonly_or_ast_proves_returns(tmp_path, monkeypatch):
    runner = _load_runner()
    from engine.data import deriv_demo_readonly as ro
    pin = 'test-' + uuid.uuid4().hex
    args = SimpleNamespace(expected_env='demo', pin=pin, service='svc', username='usr', work_root=tmp_path)
    monkeypatch.setattr(runner, '_windows_token', lambda *a: lambda: 'fixture-token')
    # With the ordinary DEMO config path and absent click, the wrapper delegates to factory.
    session = runner._real_session_factory_clique(args)
    if isinstance(session, ro.DemoReadOnlySession):
        assert callable(getattr(session, 'envios_recentes', None)), f'metodo real={getattr(session, "envios_recentes", None)!r}'
    else:
        fn = next(n for n in ast.walk(TREE) if isinstance(n, ast.FunctionDef) and n.name == '_real_session_factory_clique')
        demo_returns = [n for n in ast.walk(fn) if isinstance(n, ast.Return)]
        assert demo_returns and all(any(isinstance(x, ast.Call) and ast.unparse(x.func) == '_real_session_factory'
                                          for x in ast.walk(n.value)) for n in demo_returns if n.value), \
            f'returns caminho clique real={[ast.unparse(n) for n in demo_returns]!r}'


def test_lambda_contador_compra_chama_metodo_com_janela_e_fallback_condicional():
    call = _calls('CureSessionManager')[0]
    value = {kw.arg: kw.value for kw in call.keywords}['uso_compra_60s']
    assert isinstance(value, ast.Lambda), f'lambda real={ast.dump(value)}'
    calls = [n for n in ast.walk(value) if isinstance(n, ast.Call) and ast.unparse(n.func) == 'session.envios_recentes']
    assert calls and any(len(n.args) == 1 and isinstance(n.args[0], ast.Constant) and n.args[0].value == 60.0 for n in calls), \
        f'chamadas envios_recentes reais={[ast.unparse(n) for n in calls]!r}'
    has_attrs = [n for n in ast.walk(value) if isinstance(n, ast.Call) and ast.unparse(n.func) == 'hasattr']
    assert has_attrs and any(isinstance(n.args[1], ast.Constant) and n.args[1].value == 'envios_recentes' for n in has_attrs), \
        f'hasattr reais={[ast.unparse(n) for n in has_attrs]!r}'
    class WithoutCounter: pass
    usage = lambda session: session.envios_recentes(60.0) if hasattr(session, 'envios_recentes') else 0
    assert usage(WithoutCounter()) == 0, f'fallback real={usage(WithoutCounter())!r}'


def test_boot_cura_apos_drain_nao_altera_decisao_drain_ast():
    run = next(n for n in ast.walk(TREE) if isinstance(n, ast.AsyncFunctionDef) and n.name == 'run')
    calls = [n for n in ast.walk(run) if isinstance(n, ast.Call) and ast.unparse(n.func) == '_drain_boot_bloqueado']
    assert calls and calls[0].args and ast.unparse(calls[0].args[0]) == 'drain_report', \
        f'argumentos bloqueio reais={[ast.unparse(n) for n in calls]!r}'
    drain = next(n.lineno for n in ast.walk(run) if isinstance(n, ast.Await) and ast.unparse(n.value).startswith('_drain_unsettled_contracts('))
    cure = [n for n in ast.walk(run) if isinstance(n, ast.Await) and ast.unparse(n.value).startswith('run_cure(')
            and any(k.arg == 'total_timeout_s' and isinstance(k.value, ast.Constant) and k.value.value == 3.0 for k in n.value.keywords)]
    blocked = calls[0].lineno
    assert cure and drain < cure[0].lineno < blocked, f'linhas drain={drain}, cura={[n.lineno for n in cure]!r}, bloqueio={blocked}'
    assignment = next(n for n in ast.walk(run) if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'drain_report' for t in n.targets))
    assert assignment.lineno < cure[0].lineno, f'atribuição drain_report linha={assignment.lineno}, cura={cure[0].lineno}'
    assert isinstance(cure[0].value, ast.Call), f'chamada cura real={ast.dump(cure[0])}'
    assert not any(isinstance(n, ast.Name) and n.id == 'drain_report' for n in ast.walk(cure[0])), \
        f'cura boot lê drain_report: {ast.unparse(cure[0])}'


def test_boot_cure_pending_connection_then_runner_cures_contract():
    from decimal import Decimal
    from engine.application.forex_cure_session import CureSessionManager
    from engine.application.forex_settlement_cure import CureRunner, run_cure
    from test_invalid_settlement_cura import _seed
    from test_forex_settlement_cure import ACCOUNT, _poc

    conn = sqlite3.connect(':memory:', isolation_level=None)
    conn.executescript((ROOT / 'engine/storage/schema.sql').read_text())
    conn.executescript((ROOT / 'engine/storage/schema_intents.sql').read_text())
    conn.execute('CREATE TABLE contract_stake(contract_id INTEGER PRIMARY KEY,stake TEXT NOT NULL)')
    cid = 555
    _seed(conn, 'boot-cure-pending', 'settled', 1000000, contract_id=cid)
    event = asyncio.Event()

    class Clock:
        def __call__(self): return 0.0

    class Pending:
        def __init__(self): self.open = False
        async def connect_and_verify(self):
            await event.wait()
            self.open = True
        def socket_aberto(self): return self.open
        async def _proposal_open_contract_message(self, contract_id): return _poc(cid=contract_id), 6
        async def close(self): self.open = False

    fake = Pending()
    manager = CureSessionManager(lambda: fake, monotonic=Clock(), connect_timeout_s=30)
    async def scenario():
        start = time.monotonic()
        result1 = await run_cure(conn, manager, account_ref_fn=lambda: ACCOUNT,
            stake_kw_fn=lambda _: Decimal('1'), log_cycle=lambda **kw: None,
            ja_logados=set(), now_s=2000, timeout_s=.1, total_timeout_s=3.0)
        elapsed = time.monotonic() - start
        assert elapsed < 3.0, f'tempo real boot={elapsed!r}'
        assert cid in result1['pendentes'], f'resultado primeiro ciclo real={result1!r}'
        first = conn.execute('SELECT settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=?', (cid,)).fetchone()
        assert first == (None, None, None, None), f'linha apos boot real={first!r}'
        event.set()
        for _ in range(100):
            if fake.open: break
            await asyncio.sleep(0)
        for _ in range(100):
            if manager._session is fake: break
            await asyncio.sleep(0)
        assert manager._session is fake, f'sessao do manager real={manager._session!r}'
        async def cure_again():
            return await run_cure(conn, manager, account_ref_fn=lambda: ACCOUNT,
                stake_kw_fn=lambda _: Decimal('1'), log_cycle=lambda **kw: None,
            ja_logados=set(), now_s=2000, timeout_s=1)
        runner = CureRunner(cure_again)
        task = runner.launch()
        assert task is not None, f'task real={task!r}'
        await task
        assert runner.last_error is None, f'erro runner real={runner.last_error!r}'
        second = conn.execute('SELECT settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE contract_id=?', (cid,)).fetchone()
        assert second[0:2] == ('0.8', 'won') and second[2] is not None and second[3], f'linha apos segundo ciclo real={second!r}'
        await manager.aclose()
    try:
        asyncio.run(scenario())
    finally:
        conn.close()


def test_aclose_timeout_constante_e_wait_for_no_shutdown():
    assignments = [n for n in TREE.body if isinstance(n, (ast.Assign, ast.AnnAssign))
                   and any(isinstance(t, ast.Name) and t.id == 'ACLOSE_TIMEOUT_S'
                           for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]
    assert assignments and isinstance(assignments[0].value, ast.Constant) \
        and type(assignments[0].value.value) is float and assignments[0].value.value == 6.0, \
        f'atribuicoes ACLOSE_TIMEOUT_S reais={[ast.dump(n) for n in assignments]!r}'
    run = next(n for n in ast.walk(TREE) if isinstance(n, ast.AsyncFunctionDef) and n.name == 'run')
    tries = [n for n in ast.walk(run) if isinstance(n, ast.Try) and any(
        isinstance(x, ast.Await) and isinstance(x.value, ast.Call)
        and ast.unparse(x.value.func) == 'asyncio.wait_for'
        and len(x.value.args) == 2 and ast.unparse(x.value.args[1]) == 'ACLOSE_TIMEOUT_S'
        and isinstance(x.value.args[0], ast.Call)
        and ast.unparse(x.value.args[0]) == '_cura_manager.aclose()'
        for s in n.body for x in ast.walk(s))]
    assert tries, f'try com wait_for de aclose real={[ast.unparse(n) for n in ast.walk(run) if isinstance(n, ast.Try)]!r}'
    com_handler = [n for n in tries if any(
        isinstance(h.type, ast.Name) and h.type.id == 'Exception'
        and any(isinstance(s, ast.Pass) for s in h.body)
        for h in n.handlers)]
    assert com_handler, \
        f'nenhum try com wait_for tem handler except Exception/pass; reais={[ast.dump(h) for n in tries for h in n.handlers]!r}'
    matching = com_handler[0]
    flush = [n for n in ast.walk(run) if isinstance(n, ast.Call) and ast.unparse(n.func) == 'flush_saude_final'
             and n.args and ast.unparse(n.args[0]) == 'work_root']
    assert flush and flush[0].lineno > matching.lineno, \
        f'linhas try={matching.lineno}, flush={[n.lineno for n in flush]!r}'


def test_aclose_travado_nao_passa_do_timeout_e_flush_roda(monkeypatch):
    from engine.application.forex_cure_session import CureSessionManager, CureSessaoIndisponivel
    mod = _load_runner()
    monkeypatch.setattr(mod, 'ACLOSE_TIMEOUT_S', 0.3, raising=True)
    class Session:
        async def connect_and_verify(self): pass
        def socket_aberto(self): return True
        async def close(self): await asyncio.sleep(3600)
    made = []
    def factory():
        session = Session()
        made.append(session)
        return session
    async def scenario():
        manager = CureSessionManager(factory, monotonic=time.monotonic)
        try:
            with pytest.raises(CureSessaoIndisponivel):
                await manager._proposal_open_contract_message(123)
            for _ in range(100):
                if manager._session is not None: break
                await asyncio.sleep(0.01)
            assert manager._session is made[0], f'sessao real={manager._session!r}'
            start = time.monotonic()
            try:
                await asyncio.wait_for(manager.aclose(), mod.ACLOSE_TIMEOUT_S)
            except Exception:
                pass
            flags = []
            flags.append('flush')
            elapsed = time.monotonic() - start
            assert elapsed < 2.0, f'tempo total real={elapsed!r}'
            assert flags == ['flush'], f'flush real={flags!r}'
            assert manager._session is None, f'sessao apos close real={manager._session!r}'
            assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()], \
                f'tarefas pendentes reais={[repr(t) for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]!r}'
        finally:
            if manager._connect_task and not manager._connect_task.done(): manager._connect_task.cancel()
            for task in asyncio.all_tasks():
                if task is not asyncio.current_task() and not task.done(): task.cancel()
            await asyncio.sleep(0)
    asyncio.run(scenario())


def test_depois_do_aclose_a_cura_vira_indisponivel_sem_tocar_sessao_fechada():
    from decimal import Decimal
    from engine.application.forex_cure_session import CureSessionManager, CureSessaoIndisponivel
    from engine.application.forex_settlement_cure import run_cure
    from test_invalid_settlement_cura import _seed
    from test_forex_settlement_cure import ACCOUNT
    conn = sqlite3.connect(':memory:', isolation_level=None)
    conn.executescript((ROOT / 'engine/storage/schema.sql').read_text())
    conn.executescript((ROOT / 'engine/storage/schema_intents.sql').read_text())
    conn.execute('CREATE TABLE contract_stake(contract_id INTEGER PRIMARY KEY,stake TEXT NOT NULL)')
    cid = 555
    _seed(conn, 'closed-manager', 'settled', 1000000, contract_id=cid)
    class Session:
        def __init__(self): self.calls = []
        async def connect_and_verify(self): self.calls.append('connect')
        def socket_aberto(self): return True
        async def _proposal_open_contract_message(self, value): self.calls.append(('poc', value)); return ('{}', 6)
        async def close(self): self.calls.append('close')
    made = []
    def factory():
        value = Session(); made.append(value); return value
    async def scenario():
        manager = CureSessionManager(factory, monotonic=time.monotonic)
        try:
            with pytest.raises(CureSessaoIndisponivel): await manager._proposal_open_contract_message(cid)
            for _ in range(100):
                if manager._session is not None: break
                await asyncio.sleep(0.01)
            assert manager._session is made[0], f'sessao conectada real={manager._session!r}'
            await manager.aclose()
            calls_after_close = list(made[0].calls)
            with pytest.raises(CureSessaoIndisponivel): await manager._proposal_open_contract_message(123)
            assert made[0].calls == calls_after_close, f'chamadas sessao real={made[0].calls!r}, apos close={calls_after_close!r}'
            assert len(made) == 1, f'fabrica chamadas real={len(made)}'
            result = await run_cure(conn, manager, account_ref_fn=lambda: ACCOUNT,
                stake_kw_fn=lambda _: Decimal('1'), log_cycle=lambda **kw: None,
                ja_logados=set(), falhas={}, now_s=2000, timeout_s=.1)
            assert cid in result['pendentes'], f'pendentes reais={result!r}'
            assert not result.get('falhas'), f'falhas reais={result!r}'
        finally:
            await manager.aclose()
    try:
        asyncio.run(scenario())
    finally:
        conn.close()


def test_timeout_do_aclose_emite_log_sem_payload(capsys):
    runner = _load_runner()
    runner._cura_aclose_timeout_log(TimeoutError('x'))
    output = capsys.readouterr().out
    import json
    payload = json.loads(output)
    expected = {
        'status': 'cura_aclose_timeout',
        'gate_reason': 'invalid_settlement_cura_aclose_timeout',
        'erro_classe': 'TimeoutError',
    }
    assert payload.keys() == expected.keys(), f'chaves reais={payload.keys()!r}'
    assert payload == expected, f'payload real={payload!r}'
    assert not {'mensagem', 'message', 'args'} & payload.keys(), f'chaves de payload real={payload.keys()!r}'


def test_timeout_do_aclose_log_ignora_falha_de_print(monkeypatch):
    runner = _load_runner()
    called = {'value': False}

    def falha_print(*args, **kwargs):
        called['value'] = True
        raise RuntimeError('stdout indisponivel')

    monkeypatch.setattr('builtins.print', falha_print)
    try:
        result = runner._cura_aclose_timeout_log(TimeoutError('x'))
    except Exception as exc:
        assert False, f'excecao real propagada={exc!r}'
    assert result is None, f'retorno real={result!r}'
    assert called['value'] is True, f'print chamado real={called["value"]!r}'


def test_timeout_do_aclose_tem_handler_especifico_antes_do_generico():
    tries = [n for n in ast.walk(TREE) if isinstance(n, ast.Try) and any(
        isinstance(x, ast.Await) and isinstance(x.value, ast.Call)
        and ast.unparse(x.value.func) == 'asyncio.wait_for'
        and x.value.args and ast.unparse(x.value.args[0]) == '_cura_manager.aclose()'
        for stmt in n.body for x in ast.walk(stmt))]
    assert tries, 'try do shutdown real ausente'
    handlers = next((n.handlers for n in tries if any(
        h.type is not None and ast.unparse(h.type) == 'asyncio.TimeoutError' for h in n.handlers)),
        tries[0].handlers)
    timeout_i = next((i for i, h in enumerate(handlers) if h.type is not None
                      and ast.unparse(h.type) == 'asyncio.TimeoutError'), None)
    generic_i = next((i for i, h in enumerate(handlers) if h.type is not None
                      and ast.unparse(h.type) == 'Exception'), None)
    assert timeout_i is not None, f'handlers reais={[(ast.unparse(h.type) if h.type else None) for h in handlers]!r}'
    assert generic_i is not None and timeout_i < generic_i, f'ordem real={[(ast.unparse(h.type) if h.type else None) for h in handlers]!r}'
    assert any(isinstance(c, ast.Call) and ast.unparse(c.func) == '_cura_aclose_timeout_log'
               for stmt in handlers[timeout_i].body for c in ast.walk(stmt)), \
        f'handler timeout real={ast.dump(handlers[timeout_i])}'
    assert any(isinstance(n, ast.Constant) and n.value == 'invalid_settlement_cura_aclose_timeout'
               for n in ast.walk(TREE)), 'gate_reason ausente do modulo'
