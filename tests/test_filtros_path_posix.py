"""Trava da classe de bug do golden (CI 46577817789): filtro de path com
string forward-slash que nao casa path com backslash do Windows, ou
str() aplicado direto a um relative_to() — no Windows o separador e
'\\' e a comparacao falha silenciosamente. Todo path derivado de Path
deve ser normalizado com .as_posix() ANTES de virar string."""
import re
from pathlib import Path, PureWindowsPath

RAIZ = Path(__file__).resolve().parents[1]

# str() de um x.relative_to(y) sem as_posix(): gera chave/arcname
# com '\\' no Windows.
RE_STR_REL = re.compile(r'str\(\s*[\w.\[\]()]+\.relative_to\([^)]*\)\s*\)')


def _arquivos_py():
    from tests.helpers.arquivos_rastreados import rastreados
    return [f for f in rastreados(RAIZ, 'engine', 'scripts', 'portable',
                                  'installer', 'ops', 'tests')
            if f.endswith('.py')]


def test_nenhum_str_relative_to_sem_as_posix():
    ruins = []
    for rel in _arquivos_py():
        texto = (RAIZ / rel).read_text(encoding='utf-8')
        for m in RE_STR_REL.finditer(texto):
            if 'as_posix' not in m.group(0):
                ruins.append(rel)
                break
    assert ruins == []


def test_filtro_volateis_casa_path_windows():
    # regressao do run 46577817789: 'saude-fontes/' nao casava
    # 'saude-fontes\\saude_fontes.json' -> timestamp real entrou no digest
    from tests.test_golden_borda_off_byte_a_byte import _e_volatil
    rel = (PureWindowsPath('saude-fontes') / 'saude_fontes.json').as_posix()
    assert _e_volatil(rel)
