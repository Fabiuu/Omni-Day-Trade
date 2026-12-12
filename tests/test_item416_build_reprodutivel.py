"""Item 416 (ordem expressa do dono): o build do pacote e
BYTE-REPRODUTIVEL - duas execucoes do MESMO commit geram o MESMO
sha256. mtime fixo (epoch do commit), uid/gid/uname zerados, ordem de
arquivos deterministica e gzip com mtime=0."""
import gzip
import hashlib
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import empacota_runner as emp  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
EPOCH = 1765500000


def _arvore(base: Path, mtime: int) -> Path:
    pkg = base / 'pkg'
    (pkg / 'sub').mkdir(parents=True)
    (pkg / 'a.txt').write_text('alfa\n', encoding='utf-8')
    (pkg / 'sub' / 'b.py').write_text('x = 1\n', encoding='utf-8')
    for p in sorted(pkg.rglob('*')):
        os.utime(p, (mtime, mtime))
    os.utime(pkg, (mtime, mtime))
    return pkg


def test_duas_arvores_iguais_com_mtimes_diferentes_mesmo_sha(tmp_path):
    a = _arvore(tmp_path / 'um', 100000)
    b = _arvore(tmp_path / 'dois', 999999999)
    o1, o2 = tmp_path / 'p1.tar.gz', tmp_path / 'p2.tar.gz'
    emp.tar_gz_deterministico(a, 'pkg', o1, EPOCH)
    emp.tar_gz_deterministico(b, 'pkg', o2, EPOCH)
    assert o1.read_bytes() == o2.read_bytes()
    # gzip SEM timestamp no header (bytes 4-7 = mtime zero)
    assert o1.read_bytes()[4:8] == b'\x00\x00\x00\x00'
    # membros normalizados: uid/gid 0, uname/gname vazios, mtime fixo
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        for m in tf.getmembers():
            assert (m.uid, m.gid, m.uname, m.gname) == (0, 0, '', '')
            assert m.mtime == EPOCH
    # ordem deterministica: mesma sequencia de nomes nas duas geracoes,
    # e a sequencia E a ordenada por nome (guarda anti-regressao)
    def nomes(blob):
        with tarfile.open(fileobj=__import__('io').BytesIO(
                gzip.decompress(blob))) as tf:
            return [m.name for m in tf.getmembers()]
    seq = nomes(o1.read_bytes())
    assert seq == nomes(o2.read_bytes())
    assert seq == sorted(seq)
    # permissoes normalizadas: so 0644 (arquivo) ou 0755 (dir/executavel)
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        for m in tf.getmembers():
            assert m.mode in (0o644, 0o755), (m.name, oct(m.mode))
    # SOURCE_DATE_EPOCH: o mtime dos membros e o epoch fixo dado ao
    # empacotador (na integracao: o epoch do commit), nunca o relogio
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        assert all(m.mtime == EPOCH for m in tf.getmembers())


def test_empacota_duas_vezes_no_mesmo_commit_mesmo_sha(tmp_path):
    if not (RAIZ / '.git').exists():
        pytest.fail('checkout sem .git: a prova de reprodutibilidade '
                    'precisa do repo completo')
    sha = subprocess.run(
        ['git', '-C', str(RAIZ), 'rev-parse', 'HEAD'],
        capture_output=True, text=True, check=True).stdout.strip()
    o1, o2 = tmp_path / 'e1.tar.gz', tmp_path / 'e2.tar.gz'
    n1, s1 = emp.empacota(RAIZ, sha, o1)
    n2, s2 = emp.empacota(RAIZ, sha, o2)
    assert n1 == n2 and n1 > 0
    assert s1 == s2
    assert s1 == hashlib.sha256(o1.read_bytes()).hexdigest()
    assert s2 == hashlib.sha256(o2.read_bytes()).hexdigest()
