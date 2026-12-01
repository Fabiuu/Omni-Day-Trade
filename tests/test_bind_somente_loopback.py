"""Guarda: nenhum servidor do engine abre em 0.0.0.0 nem sem host explicito
(acesso remoto e por tunel ou CRD)."""
import ast
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1] / 'engine'


def _chamadas_servidor():
    for f in RAIZ.rglob('*.py'):
        t = ast.parse(f.read_text(encoding='utf-8'))
        for n in ast.walk(t):
            if isinstance(n, ast.Call):
                nome = getattr(n.func, 'attr', getattr(n.func, 'id', ''))
                dono = getattr(getattr(n.func, 'value', None), 'id', '')
                if dono == 'uvicorn' and nome in ('run', 'Config'):
                    yield f, n


def test_uvicorn_sempre_com_host_explicito_e_nunca_0000():
    achados = list(_chamadas_servidor())
    assert achados
    for f, n in achados:
        kw = {k.arg: k.value for k in n.keywords}
        assert 'host' in kw, f'{f.name}:{n.lineno} sem host explicito'
        v = kw['host']
        if isinstance(v, ast.Constant):
            assert v.value not in ('0.0.0.0', '::', ''), f'{f.name}:{n.lineno}'
        else:
            # variavel/env: o padrao tem de ser loopback
            fonte = ast.unparse(v)
            assert '0.0.0.0' not in fonte


def test_orchestrator_health_padrao_loopback():
    src = (RAIZ / 'orchestrator.py').read_text(encoding='utf-8')
    assert 'host="0.0.0.0"' not in src
    assert 'ODT_HEALTH_HOST", "127.0.0.1"' in src


def test_painel_readonly_main_padrao_loopback():
    src = (RAIZ / 'api' / 'painel_readonly_main.py').read_text(encoding='utf-8')
    assert 'add_argument("--host", default="127.0.0.1")' in src
