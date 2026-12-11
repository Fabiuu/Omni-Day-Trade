"""Guarda da derivacao de pacotes do payload instalado (#347).

Causa: analysis/ ficou fora do payload fixo e a rota
/continuo/medidor-acerto respondeu 500 (ModuleNotFoundError) no app
INSTALADO; a suite nao via porque roda na raiz do repo.

Regra guardada: todo pacote python da raiz (dir com __init__.py)
importado por engine/scripts/ops, direta ou transitivamente por outro
pacote derivado, precisa estar coberto pela derivacao do
installer/build_payload.ps1 (mesma regra regex em fixpoint). Se o ps1
voltar a ser uma lista so fixa (sem a derivacao), este teste falha.
"""
import ast
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PS1 = RAIZ / 'installer' / 'build_payload.ps1'
SEMENTES = ('engine', 'scripts', 'ops')
REGEX_IMPORT = re.compile(r'^\s*(?:from|import)\s+([A-Za-z_]\w*)', re.M)


def _pacotes_raiz():
    return {p.name for p in RAIZ.iterdir()
            if p.is_dir() and (p / '__init__.py').exists()}


def _imports_ast(diretorio):
    """Raizes top-level de TODO Import/ImportFrom (inclusive tardio)."""
    raizes = set()
    for arq in (RAIZ / diretorio).rglob('*.py'):
        if '__pycache__' in arq.parts:
            continue
        try:
            arvore = ast.parse(arq.read_text(encoding='utf-8'))
        except SyntaxError:
            continue
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                raizes.update(a.name.split('.')[0] for a in no.names)
            elif isinstance(no, ast.ImportFrom) and no.level == 0 and no.module:
                raizes.add(no.module.split('.')[0])
    return raizes


def _imports_regex(diretorio):
    """Mesma regra do Select-String do build_payload.ps1."""
    raizes = set()
    for arq in (RAIZ / diretorio).rglob('*.py'):
        if '__pycache__' in arq.parts:
            continue
        raizes.update(REGEX_IMPORT.findall(
            arq.read_text(encoding='utf-8', errors='replace')))
    return raizes


def _fixpoint(sementes, extrai):
    """Fechamento transitivo sobre pacotes da raiz (regra do ps1)."""
    raiz_pkgs = _pacotes_raiz()
    derivados = set()
    fila = list(sementes)
    while fila:
        novos = []
        for pacote in fila:
            for hit in extrai(pacote):
                if (hit in raiz_pkgs and hit not in derivados
                        and hit not in sementes):
                    derivados.add(hit)
                    novos.append(hit)
        fila = novos
    return derivados


def test_ps1_tem_a_derivacao_e_nao_lista_fixa():
    fonte = PS1.read_text(encoding='utf-8')
    assert 'PAYLOAD_PACOTES' in fonte, (
        'build_payload.ps1 perdeu a derivacao de pacotes (#347): '
        'a lista fixa deixou analysis de fora uma vez')
    assert '$sementes' in fonte and 'Select-String' in fonte


def test_derivacao_cobre_todo_import_local_do_codigo_empacotado():
    cobertos_regex = set(SEMENTES) | _fixpoint(SEMENTES, _imports_regex)
    faltando_ast = set()
    for pacote in list(SEMENTES) + sorted(cobertos_regex):
        for hit in _imports_ast(pacote):
            if hit in _pacotes_raiz() and hit not in cobertos_regex:
                faltando_ast.add(hit)
    assert not faltando_ast, (
        f'pacote(s) da raiz importados pelo codigo empacotado fora da '
        f'derivacao do payload: {sorted(faltando_ast)} — o instalado '
        f'voltaria a 500 (#347)')


def test_analysis_coberto_regressao_347():
    cobertos = set(SEMENTES) | _fixpoint(SEMENTES, _imports_regex)
    assert 'analysis' in cobertos, (
        'analysis/ fora do payload: regressao do medidor 500 (#347)')
