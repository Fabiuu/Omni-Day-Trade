"""Gera o zip de staging do release (opcao a) a partir do payload do build.

Uso: python make_update_zip.py --payload installer/payload --out-dir saida
Saida: omni-update-<X.Y.Z>-<commit8>.zip + SHA256SUMS.txt (formato sha256sum).
Nao assina, nao publica e nao embute segredo: publicar no GitHub Release e
passo do Driver. Nome e versao vem de VERSION e COMMIT do payload.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import update_inplace as ui


def gera(payload, out_dir):
    payload, out_dir = Path(payload), Path(out_dir)
    try:
        versao = (payload / 'VERSION').read_text(encoding='utf-8').strip()
        commit = (payload / 'COMMIT').read_text(encoding='utf-8').strip()
    except OSError:
        raise ui.UpdateError('payload_sem_version_ou_commit')
    if re.fullmatch(r'\d+\.\d+\.\d+', versao) is None:
        raise ui.UpdateError('version_invalida')
    if re.fullmatch(r'[0-9a-f]{40}', commit) is None:
        raise ui.UpdateError('commit_invalido')
    ui.confere_manifesto_staging(payload)  # o que vai no zip ja e valido
    out_dir.mkdir(parents=True, exist_ok=True)
    nome = 'omni-update-%s-%s.zip' % (versao, commit[:8])
    destino = out_dir / nome
    h = ui.monta_staging_zip(payload, destino)
    (out_dir / 'SHA256SUMS.txt').write_text('%s  %s\n' % (h, nome),
                                            encoding='utf-8')
    return destino, h


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--payload', required=True)
    ap.add_argument('--out-dir', required=True)
    a = ap.parse_args(argv)
    try:
        destino, h = gera(a.payload, a.out_dir)
    except ui.UpdateError as exc:
        print('make_update_zip: %s' % exc)
        return 1
    print('ZIP_OK %s sha256=%s' % (destino.name, h))
    return 0


if __name__ == '__main__':
    sys.exit(main())
