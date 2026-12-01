"""Trava: leitura SQLite somente-leitura (mode=ro ou :memory:) fecha a conexao.

`with sqlite3.connect(...) as c` NAO fecha (so commita): no Windows o arquivo
fica preso (WinError 32) e tmp/rmtree/rename falham. Use
contextlib.closing(sqlite3.connect(...)). Escopo: engine/ e scripts/.
"""
import ast
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def _arquivos():
    from tests.helpers.arquivos_rastreados import rastreados
    return [RAIZ / p for p in rastreados(RAIZ, 'engine', 'scripts') if p.endswith('.py')]


def test_with_sqlite_connect_somente_leitura_usa_closing():
    achados = []
    for p in _arquivos():
        src = p.read_text(encoding='utf-8')
        for n in ast.walk(ast.parse(src)):
            if not isinstance(n, ast.With):
                continue
            for it in n.items:
                c = it.context_expr
                if (isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                        and c.func.attr == 'connect'
                        and isinstance(c.func.value, ast.Name)
                        and c.func.value.id == 'sqlite3'):
                    seg = ast.get_source_segment(src, c) or ''
                    if 'mode=ro' in seg or "':memory:'" in seg:
                        achados.append('%s:%d' % (p.relative_to(RAIZ), n.lineno))
    assert achados == [], achados
