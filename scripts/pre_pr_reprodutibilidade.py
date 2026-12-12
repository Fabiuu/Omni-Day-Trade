"""Prova a reproducibilidade do tar do runner no HEAD, sem publicar nada."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zlib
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


def _prova_plataforma(sha: str, out: Path) -> int:
    epoch = subprocess.check_output(
        ['git', 'show', '-s', '--format=%ct', sha], text=True,
    ).strip()
    with tempfile.TemporaryDirectory(prefix='omni-ci-build-') as temporario:
        raiz = Path(temporario)
        pacote, checkout = raiz / 'runner.tar.gz', raiz / 'src'
        # Executa o proprio empacotador versionado no alvo, nao o da CI.
        subprocess.run(['git', 'worktree', 'add', '--detach', str(checkout), sha], check=True)
        try:
            subprocess.run(
                [sys.executable, 'scripts/empacota_runner.py', '--sha', sha, '--out', str(pacote)],
                cwd=checkout, env=dict(os.environ, SOURCE_DATE_EPOCH=epoch), check=True,
            )
        finally:
            subprocess.run(['git', 'worktree', 'remove', '--force', str(checkout)], check=True)
        arquivos = valida_tar(pacote, int(epoch), sha)
        prova = {'commit': sha, 'epoch': epoch, 'sha256': _sha256(pacote),
                 'arquivos': arquivos, 'python': sys.version.split()[0],
                 'zlib': zlib.ZLIB_RUNTIME_VERSION}
        with gzip.open(pacote, 'rb') as bruto:
            prova['tar_sha256'] = hashlib.file_digest(bruto, 'sha256').hexdigest()
        with tarfile.open(pacote, 'r:gz') as tar:
            with tar.extractfile(f'omnidayt-{sha[:8]}/MANIFEST.sha256') as manifesto:
                prova['manifest_sha256'] = hashlib.file_digest(manifesto, 'sha256').hexdigest()
            prova['modos'] = {m.name: f'{m.mode:04o}' for m in tar.getmembers()}
            prova['executaveis'] = [m.name for m in tar.getmembers()
                                   if m.isfile() and m.mode == 0o755]
        out.write_text(json.dumps(prova, sort_keys=True) + '\n', encoding='utf-8')
        print(f'pre_pr: paridade: commit={sha} epoch={epoch} sha256={prova["sha256"]}')
    return 0


def _compara_plataformas(linux: Path, windows: Path, *, historico: bool = False) -> int:
    a, b = (json.loads(p.read_text(encoding='utf-8')) for p in (linux, windows))
    campos = ('commit', 'epoch', 'sha256', 'arquivos', 'manifest_sha256', 'tar_sha256')
    diferencas = [c for c in campos if a[c] != b[c]]
    for nome, prova in (('Linux', a), ('Windows', b)):
        resumo = {k: v for k, v in prova.items() if k != 'modos'}
        print(f'{nome}: ' + json.dumps(resumo, sort_keys=True))
    modos_a, modos_b = a['modos'], b['modos']
    if not modos_a or not modos_b:
        raise ValueError('prova sem lista de membros e modos')
    print('Linux Windows entrada do tar')
    for entrada in sorted(modos_a.keys() | modos_b.keys()):
        print(f'{modos_a.get(entrada, "----")}  {modos_b.get(entrada, "----")}  {entrada}')
    if modos_a != modos_b:
        diferencas.append('modos')
    if historico:
        original = '19d48aa97a7d361fbbe3801ea9c64b303ad4c52f'
        if a['commit'] != original or b['commit'] != original or a['epoch'] != b['epoch']:
            raise ValueError('diagnostico historico recebeu alvo incorreto')
        estado = 'DIVERGENTE (' + ', '.join(diferencas) + ')' if diferencas else 'IGUAL NESTA EXECUCAO'
        print(f'RESULTADO HISTORICO {original}: {estado}. Nao e gate do head corrigido.')
        print('Falha publicada preservada: https://github.com/Fabiuu/Omni-Day-Trade/actions/runs/48957358632/job/150580058300')
        return 0
    if diferencas:
        raise ValueError('Windows e Linux divergem: ' + ', '.join(diferencas))
    print('pre_pr: paridade Linux/Windows: OK')
    return 0


if __name__ == '__main__':
    try:
        if len(sys.argv) == 4 and sys.argv[1] == '--prova-plataforma':
            sys.exit(_prova_plataforma(sys.argv[2], Path(sys.argv[3])))
        if len(sys.argv) == 4 and sys.argv[1] in ('--compara-plataformas', '--diagnostico-historico'):
            sys.exit(_compara_plataformas(Path(sys.argv[2]), Path(sys.argv[3]),
                                          historico=sys.argv[1] == '--diagnostico-historico'))
        if len(sys.argv) != 1:
            sys.exit('uso: sem argumentos, --prova-plataforma SHA SAIDA, --compara-plataformas LINUX WINDOWS, ou --diagnostico-historico LINUX WINDOWS')
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as exc:
        sys.exit(f'pre_pr: reproducibilidade: {exc}')
