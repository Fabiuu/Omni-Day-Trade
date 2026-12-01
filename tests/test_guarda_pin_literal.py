"""Guarda de segredo: PIN literal em .py/.ps1 do host e scripts.

Procura '--pin' seguido de literal entre aspas, ou atribuicao de literal a
ODT_CFG_PIN / PinPlain / $pin. Reporta so arquivo:linha, NUNCA o valor.
"""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PASTAS = ('ops', 'scripts', 'engine')

_PADROES = (
    re.compile(r'''["']--pin["']\s*,\s*[rR]?["'][^"']+["']'''),
    re.compile(r'''(?i)(ODT_CFG_PIN|PinPlain|\$pin)\s*=\s*[rR]?["'][^"']+["']'''),
    re.compile(r'''(?i)\s-pin\s+["'][^"']+["']'''),
)
# Marcadores nao secretos (placeholders de teste/doc).
_OK = re.compile(r'''["'](x|<[^>]*>|\{[^}]*\}|%s|\$\w+|\$env:\w+|REDACTED|\[REDACTED\])["']''')


# Excecao escrita: fixture de teste do supervisor, valor de 3 letras (nao e
# formato de PIN); revisada por tamanho/classe sem imprimir o valor.
_EXCECOES = {'ops/test_supervisor_producao_v15.ps1'}


def achados_em_texto(texto):
    """Lista de numeros de linha com PIN literal (sem devolver valores)."""
    out = []
    for n, lin in enumerate(texto.splitlines(), 1):
        for pad in _PADROES:
            m = pad.search(lin)
            if m and not _OK.search(m.group(0)):
                out.append(n)
                break
    return out


def _arquivos():
    r = subprocess.run(['git', 'ls-files', *PASTAS], cwd=ROOT,
                       capture_output=True, text=True, check=True)
    for rel in r.stdout.splitlines():
        if rel.endswith(('.py', '.ps1')):
            yield rel


def test_nenhum_pin_literal_nos_py_ps1_rastreados():
    ruins = []
    for rel in _arquivos():
        if rel in _EXCECOES:
            continue
        try:
            txt = (ROOT / rel).read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for n in achados_em_texto(txt):
            ruins.append('%s:%d' % (rel, n))
    assert not ruins, 'PIN literal em: ' + ', '.join(ruins)


def test_detector_acha_e_nao_devolve_valor():
    assert achados_em_texto('x = ["--pin", "123456"]\n') == [1]
    assert achados_em_texto("$env:ODT_CFG_PIN = '9876'\n".replace('$env:', '')) == [1]
    assert achados_em_texto("run -pin '4321'\n") == [1]
    assert achados_em_texto("'--pin', $env:ODT_CFG_PIN,\n") == []
    assert achados_em_texto('args = ["--pin", "x"]\n') == []
    assert all(type(n) is int for n in achados_em_texto('["--pin", "1"]'))
