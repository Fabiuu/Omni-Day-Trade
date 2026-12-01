"""Trava: nenhum modulo muda restype/argtypes de funcao do ctypes.windll
COMPARTILHADO sem restaurar (finally), nem os.environ sem restore, fora da
lista permitida. Esse tipo de bug so aparece em ordem especifica de testes
ou no Logon real (ex.: SetPriorityClass ArgumentError no launcher)."""
import ast
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

# Permitidos (justificativa): funcoes PROPRIAS do modulo, ninguem mais as usa,
# ou entrypoint de processo isolado cujo env e dele.
PERMITIDOS_WINDLL = {
    'engine/application/windows_credential.py',   # Cred* so deste modulo
}
PERMITIDOS_ENV = {
    'engine/coletor.py',                          # entrypoint de processo proprio
    'engine/application/forex_demo_stop_server.py',  # servidor proprio
}


def _arquivos():
    from tests.helpers.arquivos_rastreados import rastreados
    return [f for f in rastreados(RAIZ, 'engine', 'scripts') if f.endswith('.py')]


def _tem_windll(no):
    return any(isinstance(n, ast.Attribute) and n.attr == 'windll'
               for n in ast.walk(no))


def _raiz(no):
    while isinstance(no, ast.Attribute):
        no = no.value
    return no.id if isinstance(no, ast.Name) else None


def _sem_restore_windll(fn):
    derivados = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign) and _tem_windll(n.value):
            for t in n.targets:
                for x in ast.walk(t):
                    if isinstance(x, ast.Name):
                        derivados.add(x.id)
    mutacoes = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if (isinstance(t, ast.Attribute) and t.attr in ('restype', 'argtypes')
                        and _raiz(t) in derivados):
                    mutacoes.append(n.lineno)
    if not mutacoes:
        return []
    restaura = False
    for n in ast.walk(fn):
        if isinstance(n, ast.Try):
            for f in n.finalbody:
                for x in ast.walk(f):
                    if (isinstance(x, ast.Assign) and any(
                            isinstance(t, ast.Attribute) and t.attr in ('restype', 'argtypes')
                            for t in x.targets)):
                        restaura = True
    return [] if restaura else mutacoes


def test_nenhum_modulo_muda_assinatura_do_windll_compartilhado_sem_restaurar():
    ruins = []
    for rel in _arquivos():
        if rel in PERMITIDOS_WINDLL:
            continue
        arv = ast.parse((RAIZ / rel).read_text(encoding='utf-8'))
        for fn in ast.walk(arv):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                ruins += [f'{rel}:{ln}' for ln in _sem_restore_windll(fn)]
    assert ruins == []


def test_os_environ_global_so_em_entrypoints_permitidos():
    ruins = []
    for rel in _arquivos():
        if rel in PERMITIDOS_ENV or rel.startswith('scripts/'):
            continue
        arv = ast.parse((RAIZ / rel).read_text(encoding='utf-8'))
        for n in ast.walk(arv):
            alvo = None
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if (isinstance(t, ast.Subscript) and isinstance(t.value, ast.Attribute)
                            and t.value.attr == 'environ'):
                        alvo = n.lineno
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and n.func.attr in ('setdefault', 'update', 'putenv')
                  and isinstance(n.func.value, ast.Attribute)
                  and n.func.value.attr == 'environ'):
                alvo = n.lineno
            if alvo:
                ruins.append(f'{rel}:{alvo}')
    assert ruins == []


def test_a_trava_pega_um_caso_ruim():
    ruim = ast.parse(
        "def f():\n    k = ctypes.windll.kernel32.Foo\n    k.restype = 1\n")
    assert _sem_restore_windll(ruim.body[0]) == [3]
    bom = ast.parse(
        "def f():\n    k = ctypes.windll.kernel32.Foo\n    try:\n"
        "        k.restype = 1\n    finally:\n        k.restype = 0\n")
    assert _sem_restore_windll(bom.body[0]) == []
