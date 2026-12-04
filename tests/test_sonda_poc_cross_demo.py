import ast
import builtins
import importlib.util
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[1] / 'scripts' / 'sonda_poc_cross_demo.py'
SPEC = importlib.util.spec_from_file_location('sonda_poc_cross_demo', SCRIPT)
sonda = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sonda)


def env(**updates):
    result = {'ODT_SONDA_SERVICE': 'svc', 'ODT_SONDA_USERNAME': 'user',
              'ODT_SONDA_PIN': 'pin-placeholder', 'ODT_SONDA_CID': '42'}
    result.update(updates)
    return result


class Session:
    def __init__(self, *, token_provider, account_pin, expected_environment):
        self.token_provider = token_provider
        self.account_pin = account_pin
        self.expected_environment = expected_environment
        self.closed = False
        self.poc_called = False
        self.connect_error = None
        self.poc_error = None

    async def connect_and_verify(self):
        if self.connect_error:
            raise self.connect_error

    async def _proposal_open_contract_message(self, cid):
        self.poc_called = True
        if self.poc_error:
            raise self.poc_error
        return ('{"proposal_open_contract":{"status":"sold", "is_sold":1,'
                '"profit":2,"sell_price":4}}', 1)

    async def close(self):
        self.closed = True


def run(fake_session=None, **kw):
    made = []

    def factory(**args):
        s = fake_session or Session(**args)
        made.append(s)
        return s

    lines = []
    result = sonda.main(env(), session_cls=kw.pop('session_cls', factory),
                        keyring_get=lambda *args: 'fake-token', out=lines.append, **kw)
    return result, lines, made


def test_happy_path_and_session_options():
    code, lines, made = run()
    assert code == 0, f'codigo inesperado: {code}'
    assert lines == ['connect=ok', 'poc=ok status=sold is_sold=1 tem_profit=True tem_sell_price=True'], f'saida inesperada: {lines}'
    assert made[0].expected_environment == 'demo', f'ambiente: {made[0].expected_environment}'
    assert made[0].account_pin == 'pin-placeholder', f'pin: {made[0].account_pin}'
    assert made[0].closed, 'close nao chamado'


@pytest.mark.parametrize('changes', [
    {'ODT_SONDA_CID': '0'}, {'ODT_SONDA_CID': 'abc'}, {'ODT_SONDA_CID': None},
])
def test_invalid_input(changes):
    values = env(**changes)
    if values.get('ODT_SONDA_CID') is None:
        values.pop('ODT_SONDA_CID')
    called = []
    lines = []
    code = sonda.main(values, session_cls=lambda **kw: called.append(kw),
                      keyring_get=lambda *a: None, out=lines.append)
    assert (lines, code, called) == (['sonda=entrada_invalida'], 2, []), f'{lines} / {code} / {called}'


def test_connect_error_closes_without_poc():
    s = Session(token_provider=lambda: None, account_pin='x', expected_environment='demo')
    s.connect_error = type('ConnectFault', (Exception,), {'codigo': 'C42'})()
    code, lines, made = run(s)
    assert (code, lines) == (1, ['connect=erro classe=ConnectFault codigo=C42 requisito=None']), f'{code} {lines}'
    assert not made[0].poc_called, 'POC foi chamado apos falha connect'
    assert made[0].closed, 'close nao chamado'


def test_poc_error():
    s = Session(token_provider=lambda: None, account_pin='x', expected_environment='demo')
    s.poc_error = type('PocFault', (Exception,), {'codigo': 'P99'})()
    code, lines, made = run(s)
    assert code == 1, f'codigo: {code}'
    assert lines == ['connect=ok', 'poc=erro classe=PocFault codigo=P99 requisito=None'], f'saida: {lines}'
    assert made[0].closed, 'close nao chamado'


def test_secrets_never_appear_in_output():
    token, pin, otp, cid = 'pat_' + 'a' * 64, 'pin-secret', 'otp-secret', '987654321'
    class Bad(Session):
        async def connect_and_verify(self):
            raise RuntimeError(token + pin + otp + cid)
    lines = []
    code = sonda.main(env(ODT_SONDA_PIN=pin, ODT_SONDA_CID=cid), session_cls=Bad,
                      keyring_get=lambda *args: token, out=lines.append)
    assert code == 1, f'codigo: {code}'
    for secret in (token, pin, otp, cid):
        assert all(secret not in line for line in lines), f'segredo exposto: {secret[:4]} em {lines}'


def test_connect_error_includes_valid_requisito():
    s = Session(token_provider=lambda: None, account_pin='x', expected_environment='demo')
    s.connect_error = type('DemoReadOnlyError', (Exception,), {'requisito': 'TOKEN_FORMAT'})()
    assert run(s)[:2] == (1, ['connect=erro classe=DemoReadOnlyError codigo=None requisito=TOKEN_FORMAT'])


def test_poc_error_includes_valid_codigo_and_null_requisito():
    s = Session(token_provider=lambda: None, account_pin='x', expected_environment='demo')
    s.poc_error = type('DemoReadOnlyError', (Exception,), {'codigo': 'ContractNotFound'})()
    assert run(s)[:2] == (1, ['connect=ok', 'poc=erro classe=DemoReadOnlyError codigo=ContractNotFound requisito=None'])


@pytest.mark.parametrize('value', [
    'token_format', 'TOKEN FORMAT', 'A' * 65, 'TOKEN_FORMAT mensagem secreta',
])
def test_invalid_requisito_is_null(value):
    s = Session(token_provider=lambda: None, account_pin='x', expected_environment='demo')
    s.connect_error = type('DemoReadOnlyError', (Exception,), {'requisito': value})()
    assert run(s)[:2] == (1, ['connect=erro classe=DemoReadOnlyError codigo=None requisito=None'])


def test_error_without_requisito_is_null():
    s = Session(token_provider=lambda: None, account_pin='x', expected_environment='demo')
    s.connect_error = RuntimeError('private message')
    assert run(s)[:2] == (1, ['connect=erro classe=RuntimeError codigo=None requisito=None'])


def test_keyring_exception_message_is_not_output():
    class error(Exception):
        pass
    class Bad(Session):
        async def connect_and_verify(self):
            await self.token_provider()
    lines = []
    def keyring_get(*args):
        raise error('fake-secret-value')
    code = sonda.main(env(), session_cls=Bad, keyring_get=keyring_get, out=lines.append)
    assert code == 1
    assert lines == ['connect=erro classe=error codigo=None requisito=None']
    assert all('fake-secret-value' not in line for line in lines)


def test_no_disk_writes(monkeypatch):
    original = builtins.open
    def guarded(file, mode='r', *args, **kwargs):
        assert not any(flag in mode for flag in 'wax+'), f'escrita em disco: {mode}'
        return original(file, mode, *args, **kwargs)
    monkeypatch.setattr(builtins, 'open', guarded)
    assert run()[0] == 0
    s = Session(token_provider=lambda: None, account_pin='x', expected_environment='demo')
    s.connect_error = RuntimeError('safe')
    assert run(s)[0] == 1


def test_ast_only_readonly_calls_and_demo_literal():
    tree = ast.parse(SCRIPT.read_text(encoding='utf-8'))
    bad_calls = {'buy', 'proposal', 'sell', '_portfolio'}
    calls = {node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
             for node in ast.walk(tree) if isinstance(node, ast.Call)
             and (isinstance(node.func, ast.Attribute) or isinstance(node.func, ast.Name))}
    assert not (calls & bad_calls), f'chamadas proibidas: {calls & bad_calls}'
    assert 'connect_and_verify' in calls and '_proposal_open_contract_message' in calls and 'close' in calls, f'chamadas permitidas ausentes: {calls}'
    assert any(isinstance(node, ast.Constant) and node.value == 'demo'
               for node in ast.walk(tree)), 'literal demo ausente'
    assert not any(isinstance(node, ast.Constant) and node.value == 'real'
                   for node in ast.walk(tree)), 'literal real encontrado'
