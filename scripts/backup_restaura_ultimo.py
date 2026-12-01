"""Restore REAL do ultimo backup do proprio PC, numa pasta ISOLADA (pacote 7,
ordem do usuario 30/11). So leitura sobre o backup e sobre o work: nao cria
backup novo, nao toca no Drive, no dry nem no banco em uso. Decifra o .enc mais
recente de <root>/backups para <root>/backups/_restore_isolado_<epoch> (destino
vazio obrigatorio, verify_restore faz integrity_check de cada DB), imprime so
contagens e hashes (nunca conteudo) e apaga a pasta isolada no fim.
Senha so por OMNI_BACKUP_PASS no ambiente do processo, nunca por argumento.

Uso: OMNI_BACKUP_PASS=... python scripts/backup_restaura_ultimo.py --root <root>"""
import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import engine.ops.backup as _B  # noqa: E402
from engine.ops.backup import verify_restore  # noqa: E402
from scripts.backup_teste_restauracao import _senha_so_do_ambiente  # noqa: E402


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def ultimo_backup(pasta):
    """Maior epoch entre backup-<epoch>.enc com manifesto par; None se nao ha."""
    achados = []
    for p in Path(pasta).glob('backup-*.enc'):
        num = p.name[len('backup-'):-len('.enc')]
        man = p.with_name(p.name[:-len('.enc')] + '.manifest.json')
        if num.isdigit() and man.is_file():
            achados.append((int(num), p))
    return max(achados)[1] if achados else None


def restaura_ultimo(root, *, now=None, manter=False):
    root = Path(root).resolve()
    pasta = root / 'backups'
    enc = ultimo_backup(pasta)
    if enc is None:
        raise ValueError('nenhum backup encontrado em ' + str(pasta))
    agora = int(time.time()) if now is None else int(now)
    dest = pasta / ('_restore_isolado_%d' % agora)
    original = _B._password
    _B._password = _senha_so_do_ambiente
    try:
        res = verify_restore(enc, root, dest)
        arquivos = [dict(rel=p.relative_to(dest).as_posix(),
                         bytes=p.stat().st_size, sha256=_sha(p))
                    for p in sorted(dest.rglob('*')) if p.is_file()]
        return dict(ok=bool(res.get('verified')) and bool(arquivos),
                    backup=enc.name, enc_sha256=_sha(enc),
                    arquivos=arquivos, total=len(arquivos),
                    pasta_apagada=not manter)
    finally:
        _B._password = original
        if not manter:
            shutil.rmtree(dest, ignore_errors=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--root', required=True)
    p.add_argument('--manter', action='store_true',
                   help='nao apaga a pasta isolada (para inspecao)')
    a = p.parse_args()
    print(json.dumps(restaura_ultimo(a.root, manter=a.manter), indent=1))
