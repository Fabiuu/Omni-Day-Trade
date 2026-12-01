"""Lista de arquivos do repo para travas AST/texto: git ls-files quando ha
.git; senao (pacote instalado no PC, sem .git) varre a arvore. Mesma lista
nos dois casos, so fora de caches/venv."""
import os
import subprocess
from pathlib import Path

_FORA = {'.git', '__pycache__', '.pytest_cache', 'node_modules', 'venv', '.venv'}


def rastreados(raiz, *prefixos):
    raiz = Path(raiz)
    try:
        out = subprocess.run(['git', 'ls-files', *prefixos], cwd=raiz,
                             capture_output=True, text=True, check=True).stdout
        achados = [p for p in out.split('\n') if p]
        if achados:
            return achados
    except (OSError, subprocess.CalledProcessError):
        pass
    achados = []
    bases = [raiz / p for p in prefixos] if prefixos else [raiz]
    for base in bases:
        for dp, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in _FORA]
            for f in files:
                achados.append((Path(dp) / f).relative_to(raiz).as_posix())
    return sorted(achados)
