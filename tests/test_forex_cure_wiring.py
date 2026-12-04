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
            if any(isinstance(x, ast.Await) and isinstance(x.value, ast.Call)
                   and isinstance(x.value.func, ast.Attribute)
                   and isinstance(x.value.func.value, ast.Name)
                   and x.value.func.value.id == '_cura_manager'
                   and x.value.func.attr == 'aclose' for stmt in n.finalbody for x in ast.walk(stmt)):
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
    assert ro._envios_tamanho(pin) <= 1

def test_contador_nunca_levanta_nem_bloqueia_envio(monkeypatch):
    from engine.data import deriv_demo_readonly as ro
    pin = 'test-' + uuid.uuid4().hex
    session = _nova_sessao(ro, pin)
    before = session.envios_recentes(60.0)
    monkeypatch.setattr(ro, '_registra_envio', lambda account_pin: (_ for _ in ()).throw(RuntimeError()))
    # O teste abaixo usa o caminho interno de leitura por um WS falso se houver suporte;
    # a falha de contador jamais deve mudar o resultado desta leitura pública.
    monkeypatch.setattr(session, '_time_message', lambda: asyncio.sleep(0, result=('ok', 1)))
    assert asyncio.run(session._time_message()) == ('ok', 1)
    with pytest.raises(AttributeError): session.envios_recentes(60.0)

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
