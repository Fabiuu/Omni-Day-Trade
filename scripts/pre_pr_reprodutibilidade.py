"""Prova a reproducibilidade do tar do runner no HEAD, sem publicar nada."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


def valida_tar(pacote: Path, epoch: int, sha: str) -> int:
    with pacote.open('rb') as f:
        header = f.read(10)
    if len(header) != 10 or header[:2] != b'\x1f\x8b' or header[4:8] != b'\0' * 4:
        raise ValueError('header gzip nao tem mtime zero')
    with tarfile.open(pacote, 'r:gz') as tar:
        return _valida_membros(tar, epoch, sha)


def _valida_membros(tar: tarfile.TarFile, epoch: int, sha: str) -> int:
    membros = tar.getmembers()
    nomes = [m.name for m in membros]
    if not nomes or nomes != sorted(set(nomes)):
        raise ValueError('membros vazios, duplicados ou fora da ordem lexicografica')
    raiz = f'omnidayt-{sha[:8]}'
    if nomes[0] != raiz or not membros[0].isdir():
        raise ValueError('raiz do tar nao corresponde ao commit')
    arquivos = {}
    for m in membros:
        rel = Path(m.name)
        if rel.parts[0] != raiz or '..' in rel.parts or not (m.isdir() or m.isfile()):
            raise ValueError(f'membro inesperado no tar: {m.name}')
        if {'__pycache__', '.pytest_cache'}.intersection(rel.parts) or rel.suffix in {'.pyc', '.pyo'}:
            raise ValueError(f'cache nao pode entrar no tar: {m.name}')
        if m.mode not in (0o644, 0o755) or (m.isdir() and m.mode != 0o755):
            raise ValueError(f'modo nao normalizado {m.mode:o}: {m.name}')
        if (m.uid, m.gid, m.uname, m.gname) != (0, 0, '', ''):
            raise ValueError(f'proprietario nao normalizado: {m.name}')
        if m.mtime != epoch:
            raise ValueError(f'mtime diferente de SOURCE_DATE_EPOCH: {m.name}')
        if m.isfile():
            arquivos[m.name.removeprefix(raiz + '/')] = m

    manifesto = arquivos.pop('MANIFEST.sha256', None)
    if manifesto is None:
        raise ValueError('MANIFEST.sha256 ausente no tar')
    with tar.extractfile(manifesto) as f:
        linhas = f.read().decode('utf-8').splitlines()
    if not linhas or linhas[0] != f'commit: {sha}':
        raise ValueError('commit do MANIFEST nao corresponde ao HEAD')
    esperados = {}
    for linha in linhas[1:]:
        match = re.fullmatch(r'([0-9a-f]{64})  \./(.+)', linha)
        if not match or match[2] in esperados:
            raise ValueError('linha invalida ou duplicada no MANIFEST')
        esperados[match[2]] = match[1]
    if not esperados or esperados.keys() != arquivos.keys():
        raise ValueError('conjunto de arquivos do tar diverge do MANIFEST')
    for nome, digest in esperados.items():
        with tar.extractfile(arquivos[nome]) as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() != digest:
                raise ValueError(f'sha256 diverge do MANIFEST: {nome}')
    return len(esperados)


def _sha256(pacote: Path) -> str:
    with pacote.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def main() -> int:
    sha, commit_epoch = subprocess.check_output(
        ['git', 'show', '-s', '--format=%H%n%ct', 'HEAD'], text=True,
    ).splitlines()
    # Diferente do commit para a prova detectar se a env for ignorada.
    stamp = str(int(commit_epoch) + 1)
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
        n = valida_tar(pacotes[0], int(stamp), sha)
    print(f'pre_pr: reproducibilidade: OK (bytes, ordem, modos, mtimes e {n} hashes do MANIFEST)',
          flush=True)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as exc:
        sys.exit(f'pre_pr: reproducibilidade: {exc}')
