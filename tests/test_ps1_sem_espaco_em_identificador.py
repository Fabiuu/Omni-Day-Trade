"""Guarda: nenhuma variavel/funcao de .ps1, .sh ou .py pode ter espaco no
meio do identificador (substituicao de nome que deixou um nome com espaco no meio:
erro de parse em producao). Rodavel em Linux, sem PowerShell."""
import re
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
# palavra colada + ' dono' + letra colada: identificador partido ao meio
PARTIDO = re.compile(r"[\$A-Za-z0-9_]o dono[A-Za-z0-9_]")


def _achados(arquivos):
    out = []
    for p in arquivos:
        for n, linha in enumerate(p.read_text(encoding='utf-8-sig', errors='replace').splitlines(), 1):
            if PARTIDO.search(linha):
                out.append('%s:%d: %s' % (p.relative_to(RAIZ), n, linha.strip()[:100]))
    return out


def _versionados():
    r = subprocess.run(['git', 'ls-files', '*.ps1', '*.sh', '*.py'], cwd=RAIZ,
                       capture_output=True, text=True, check=True)
    return [RAIZ / f for f in r.stdout.split() if not f.startswith('vendor/')]


def test_nenhum_identificador_partido_no_repo():
    assert _achados(_versionados()) == []


def test_mutante_identificador_partido_e_detectado(tmp_path):
    f = tmp_path / 'x.ps1'
    f.write_text("function F([string]$Stop" + "o donoPath) { }\n", encoding='utf-8')
    assert len(_achados_tmp(f)) == 1


def _achados_tmp(f):
    return [1 for linha in f.read_text(encoding='utf-8').splitlines() if PARTIDO.search(linha)]
