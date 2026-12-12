"""Testa a guarda do tar, inclusive falsos verdes possiveis em tar sintetico."""
import gzip
import io
import runpy
import tarfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
EPOCH = 1765500000


@pytest.mark.parametrize(('entradas', 'gzip_mtime', 'erro'), [
    ([('pkg/a.py', 0o644, EPOCH), ('pkg/z.sh', 0o755, EPOCH)], 0, None),
    ([('pkg/a.py', 0o664, EPOCH)], 0, 'modo nao normalizado'),
    ([('pkg/z.py', 0o644, EPOCH), ('pkg/a.py', 0o644, EPOCH)], 0, 'ordem'),
    ([('pkg/a.py', 0o644, EPOCH), ('pkg/a.py', 0o644, EPOCH)], 0, 'duplicados'),
    ([('pkg/a.py', 0o644, EPOCH + 1)], 0, 'SOURCE_DATE_EPOCH'),
    ([('pkg/a.py', 0o644, EPOCH)], 1, 'header gzip'),
    ([('pkg/__pycache__/a.pyc', 0o644, EPOCH)], 0, 'cache nao pode entrar'),
])
def test_valida_metadados_do_tar(tmp_path, entradas, gzip_mtime, erro):
    validar = runpy.run_path(str(RAIZ / 'scripts/pre_pr_reprodutibilidade.py'))['valida_tar']
    bruto = io.BytesIO()
    with tarfile.open(fileobj=bruto, mode='w') as tar:
        for nome, modo, epoch in entradas:
            info = tarfile.TarInfo(nome)
            info.mode = modo
            info.mtime = epoch
            tar.addfile(info)
    pacote = tmp_path / 'pacote.tar.gz'
    pacote.write_bytes(gzip.compress(bruto.getvalue(), mtime=gzip_mtime))
    if erro is None:
        validar(pacote, EPOCH)
    else:
        with pytest.raises(ValueError, match=erro):
            validar(pacote, EPOCH)
