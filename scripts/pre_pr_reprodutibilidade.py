"""Prova a reproducibilidade do tar do runner no HEAD, sem publicar nada."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


def valida_tar(pacote: Path, epoch: int) -> None:
    with pacote.open('rb') as f:
        header = f.read(10)
    if len(header) != 10 or header[:2] != b'\x1f\x8b' or header[4:8] != b'\0' * 4:
        raise ValueError('header gzip nao tem mtime zero')
    with tarfile.open(pacote, 'r:gz') as tar:
        membros = tar.getmembers()
    nomes = [m.name for m in membros]
    if not nomes or nomes != sorted(set(nomes)):
        raise ValueError('membros vazios, duplicados ou fora da ordem lexicografica')
    for m in membros:
        rel = Path(m.name)
        if {'__pycache__', '.pytest_cache'}.intersection(rel.parts) or rel.suffix in {'.pyc', '.pyo'}:
            raise ValueError(f'cache nao pode entrar no tar: {m.name}')
        if m.mode not in (0o644, 0o755) or (m.isdir() and m.mode != 0o755):
            raise ValueError(f'modo nao normalizado {m.mode:o}: {m.name}')
        if (m.uid, m.gid, m.uname, m.gname) != (0, 0, '', ''):
            raise ValueError(f'proprietario nao normalizado: {m.name}')
        if m.mtime != epoch:
            raise ValueError(f'mtime diferente de SOURCE_DATE_EPOCH: {m.name}')


def _sha256(pacote: Path) -> str:
    with pacote.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def main() -> int:
    sha, stamp = subprocess.check_output(
        ['git', 'show', '-s', '--format=%H%n%ct', 'HEAD'], text=True,
    ).splitlines()
    print(f'pre_pr: reproducibilidade: 2 builds de {sha}, SOURCE_DATE_EPOCH={stamp}',
          flush=True)
    with tempfile.TemporaryDirectory(prefix='omni-pre-pr-build-') as temporario:
        pacotes = [Path(temporario) / nome for nome in ('primeiro.tar.gz', 'segundo.tar.gz')]
        for pacote, mascara in zip(pacotes, (0o022, 0o077)):
            options = {'umask': mascara} if os.name == 'posix' else {}
            subprocess.run(
                [sys.executable, 'scripts/empacota_runner.py', '--sha', sha,
                 '--out', str(pacote)],
                env=dict(os.environ, SOURCE_DATE_EPOCH=stamp), check=True, **options,
            )
        digest_a, digest_b = map(_sha256, pacotes)
        print(f'pre_pr: reproducibilidade: sha256 A={digest_a} B={digest_b}', flush=True)
        if digest_a != digest_b:
            raise ValueError('sha256 diferentes no mesmo commit')
        valida_tar(pacotes[0], int(stamp))
    print('pre_pr: reproducibilidade: OK (bytes, ordem, modos e mtimes)', flush=True)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as exc:
        sys.exit(f'pre_pr: reproducibilidade: {exc}')
