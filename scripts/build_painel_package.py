"""Empacota o painel (layout de DEPLOY) com MANIFEST + provenance CORRETOS.

Uso: python scripts/build_painel_package.py --stage DIR --commit SHA40 \
  --artifact painel-t5c-v7-xxxxxx --out SAIDA.zip --base "nota da base"

f9s (Driver 08:16): provenance.json e GERADO do estagio + commit
resolvido agora - NUNCA herdado de pacote anterior (o v6 carregou
v5/ba78785 e build_id vazio). build_id vem de painel/.next/BUILD_ID
do estagio. MANIFEST.json cobre TODOS os arquivos (incl. provenance)
com sha256; MANIFEST.sha256 fecha o MANIFEST. Guards: sem caminho
absoluto/drive, sem backslash, sem '..'.
"""
import argparse
import datetime
import hashlib
import json
import os
import sys
import zipfile

SOURCE_REPO = 'https://github.com/Fabiuu/Omni-Day-Trade.git'
SOURCE_DIR = 'web/ + ops/painel/iniciar-painel.ps1'
NEXT_VERSION = '14.2.35'
REGENERADOS = ('MANIFEST.json', 'MANIFEST.sha256', 'provenance.json')


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _nome_ruim(name):
    if name.startswith('/') or ':' in name.split('/')[0]:
        return 'abs/drive'
    if '\\' in name:
        return 'backslash'
    if any(p == '..' for p in name.split('/')):
        return '..'
    return None


def build_package(stage, commit, artifact, out, base, *, now=None):
    if (type(commit) is not str or len(commit) != 40
            or any(c not in '0123456789abcdef' for c in commit)):
        raise SystemExit('commit precisa ser sha1 hex de 40 chars')
    entries = {}
    for root, dirs, files in os.walk(stage):
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, stage).replace(os.sep, '/')
            if rel in REGENERADOS:
                continue
            with open(full, 'rb') as fh:
                entries[rel] = fh.read()
    for n in list(entries):
        ruim = _nome_ruim(n)
        if ruim:
            raise SystemExit('GUARD FALHOU (local): %s [%s]' % (n, ruim))
    bid_path = os.path.join(stage, 'painel', '.next', 'BUILD_ID')
    build_id = ''
    if os.path.isfile(bid_path):
        with open(bid_path, encoding='utf-8') as fh:
            build_id = fh.read().strip()
    instante = now or datetime.datetime.now(datetime.timezone.utc)
    prov = {
        'artifact': artifact,
        'source_repo': SOURCE_REPO,
        'source_commit': commit,
        'source_dir': SOURCE_DIR,
        'build_id': build_id,
        'next_version': NEXT_VERSION,
        'staged_at_utc': instante.strftime('%Y-%m-%dT%H:%M:%SZ'),
        'base': base,
    }
    entries['provenance.json'] = json.dumps(
        prov, indent=1, sort_keys=True).encode('utf-8')
    man = {'build': artifact, 'commit': commit, 'base': base,
           'files': {n: _sha(c) for n, c in sorted(entries.items())}}
    mb = json.dumps(man, indent=1, sort_keys=True).encode('utf-8')
    entries['MANIFEST.json'] = mb
    entries['MANIFEST.sha256'] = (
        _sha(mb) + '  MANIFEST.json\n').encode('ascii')
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for n in sorted(entries):
            z.writestr(n, entries[n])
    with open(out, 'rb') as fh:
        h = _sha(fh.read())
    return dict(out=out, zip_sha256=h, entries=len(entries),
                files=len(man['files']), build_id=build_id)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', required=True)
    ap.add_argument('--commit', required=True)
    ap.add_argument('--artifact', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--base', required=True)
    args = ap.parse_args(argv)
    r = build_package(args.stage, args.commit, args.artifact, args.out,
                      args.base)
    print(json.dumps(r, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
