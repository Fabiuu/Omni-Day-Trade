"""Todo pacote de terceiro importado no TOPO de um modulo de engine/ tem de estar no
requirements.txt (o instalador leva so o que esta la). Origem: collector_health fazia
`import jsonschema` no topo, a lib nao estava em nenhum requirements, e o painel da PC
quebraria. Varre por AST os imports de nivel de modulo (inclui os dentro de try/if no
nivel de modulo; imports dentro de funcao/classe nao contam) e ignora stdlib e modulos
internos do repo."""
import ast
import pathlib
import re
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]

# nome de IMPORT -> nome de pacote no pip (so os que diferem; o resto normaliza igual)
IMPORT_PARA_PIP = {
    'yaml': 'pyyaml',
    'dotenv': 'python-dotenv',
    'dateutil': 'python-dateutil',
    'bs4': 'beautifulsoup4',
    'PIL': 'pillow',
    'pandas_ta': 'pandas-ta',
    'googleapiclient': 'google-api-python-client',
    'google_auth_oauthlib': 'google-auth-oauthlib',
    'google': 'google-api-python-client',  # namespace google.*: auth/oauth2 vem com a API client
    'pydantic_settings': 'pydantic-settings',
}


def _norm(nome):
    return re.sub(r'[-_.]+', '-', nome).lower()


def _requirements(arquivo='requirements.txt'):
    nomes = set()
    for linha in (RAIZ / arquivo).read_text(encoding='utf-8').splitlines():
        linha = linha.split('#', 1)[0].strip()
        if not linha or linha.startswith(('-', 'http://', 'https://')):
            continue
        m = re.match(r'^([A-Za-z0-9][A-Za-z0-9._-]*)', linha)
        if m:
            nomes.add(_norm(m.group(1)))
    return nomes


def _imports_de_topo(tree):
    achados = []

    def varre(corpo):
        for no in corpo:
            if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(no, ast.Import):
                achados.extend((a.name.split('.')[0], no.lineno) for a in no.names)
            elif isinstance(no, ast.ImportFrom):
                if no.level == 0 and no.module:
                    achados.append((no.module.split('.')[0], no.lineno))
            else:
                for campo in ('body', 'orelse', 'finalbody'):
                    sub = getattr(no, campo, None)
                    if isinstance(sub, list):
                        varre(sub)
                for h in getattr(no, 'handlers', []) or []:
                    varre(h.body)
    varre(tree.body)
    return achados


def _internos():
    nomes = {p.name for p in RAIZ.iterdir() if p.is_dir()}
    nomes |= {p.stem for p in RAIZ.glob('*.py')}
    return nomes


def terceiros_de_engine():
    std = set(sys.stdlib_module_names)
    internos = _internos()
    res = {}
    for f in sorted((RAIZ / 'engine').rglob('*.py')):
        tree = ast.parse(f.read_text(encoding='utf-8'), filename=str(f))
        for mod, linha in _imports_de_topo(tree):
            if mod in std or mod in internos or mod == '__future__':
                continue
            res.setdefault(mod, []).append(f'{f.relative_to(RAIZ).as_posix()}:{linha}')
    return res


def test_todo_terceiro_importado_no_topo_de_engine_esta_no_requirements():
    reqs = _requirements()
    faltando = {}
    for mod, onde in terceiros_de_engine().items():
        pip = _norm(IMPORT_PARA_PIP.get(mod, mod))
        if pip not in reqs:
            faltando[mod] = onde[:3]
    assert not faltando, (
        'pacote(s) de terceiro importados no topo de engine/ e ausentes de requirements.txt '
        '(adicione com versao fixa; o instalador leva so o que esta la): %r' % faltando)


def test_scanner_enxerga_jsonschema_do_collector_health():
    # prova de que o scanner pega o caso que originou o teste (nao e vacuo)
    achados = terceiros_de_engine()
    assert any(o.startswith('engine/collector_health.py:') for o in achados.get('jsonschema', []))
    assert achados  # ha terceiros em engine/


def test_scanner_conta_topo_e_try_if_mas_nao_funcao_nem_relativo():
    fonte = (
        'import os\nimport zlib_ng\n'
        'try:\n    import tomli_w\nexcept ImportError:\n    import outro_pkg\n'
        'if True:\n    from lib_if import x\n'
        'from . import rel\nfrom .rel import y\n'
        'def f():\n    import dentro_de_funcao\n'
        'class C:\n    import dentro_de_classe\n'
    )
    mods = {m for m, _ in _imports_de_topo(ast.parse(fonte))}
    assert mods == {'os', 'zlib_ng', 'tomli_w', 'outro_pkg', 'lib_if'}
