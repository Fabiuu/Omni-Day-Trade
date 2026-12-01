"""Aceite de restauracao do backup (o dono 28/11): cria um backup cifrado das
fontes, restaura numa pasta temporaria DENTRO do root (o verify_restore so
aceita destino sob o root), compara cada arquivo com o original e imprime o
sha256 de linha de base. Nao toca no backup diario, no Drive nem no work_root.
Senha so pelo cofre/ambiente (OMNI_BACKUP_PASS), nunca em argumento.

Uso: OMNI_BACKUP_PASS=... python scripts/backup_teste_restauracao.py \
       --root . --sources engine/data/omni.db"""
import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import os  # noqa: E402
import engine.ops.backup as _B  # noqa: E402
from engine.ops.backup import create_backup, verify_restore  # noqa: E402

SQLITE_SUF = ('.db', '.sqlite', '.sqlite3')


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _contagens(p):
    """Linhas por tabela de um sqlite (somente leitura)."""
    c = sqlite3.connect(Path(p).resolve().as_uri() + '?mode=ro', uri=True)
    try:
        tabs = [r[0] for r in c.execute(
            "select name from sqlite_master where type='table' "
            "and name not like 'sqlite_%' order by name")]
        return {t: c.execute('select count(*) from "%s"' % t.replace('"', '""')
                             ).fetchone()[0] for t in tabs}
    finally:
        c.close()


def _senha_so_do_ambiente():
    """Senha SOMENTE de OMNI_BACKUP_PASS do processo (injecao nova do cofre),
    nunca do Credential Manager, de arquivo ou de argumento. Nunca logada."""
    pw = os.environ.get(_B.PASS_ENV) or ''
    if len(pw) < _B.MIN_PASS_CHARS:
        raise ValueError('%s ausente ou abaixo de %d caracteres'
                         % (_B.PASS_ENV, _B.MIN_PASS_CHARS))
    return pw


def testa_restauracao(root, sources, *, now=None):
    """Devolve dict(ok, arquivos=[{rel, igual, sha256}], enc_sha256). Levanta
    ValueError em qualquer divergencia. Apaga a pasta temporaria no fim."""
    root = Path(root).resolve()
    agora = int(time.time()) if now is None else int(now)
    base = root / 'backups' / ('_teste_restauracao_%d' % agora)
    out = base / 'enc'
    dest = base / 'restore'
    original = _B._password
    _B._password = _senha_so_do_ambiente
    try:
        fontes = [root / s for s in sources]
        man = create_backup(fontes, root, out, now=agora)
        enc = out / man['file']
        res = verify_restore(enc, root, dest)
        arquivos = []
        for s in sources:
            orig = root / s
            rest = dest / Path(s).as_posix()
            if not rest.is_file():
                raise ValueError('nao restaurado: %s' % s)
            if orig.suffix in SQLITE_SUF:
                igual = _contagens(orig) == _contagens(rest)
            else:
                igual = _sha(orig) == _sha(rest)
            if not igual:
                raise ValueError('restaurado diverge do original: %s' % s)
            arquivos.append(dict(rel=Path(s).as_posix(), igual=True,
                                 sha256=_sha(rest)))
        return dict(ok=bool(res.get('verified')), arquivos=arquivos,
                    enc_sha256=_sha(enc))
    finally:
        _B._password = original
        shutil.rmtree(base, ignore_errors=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--root', required=True)
    p.add_argument('--sources', nargs='+', required=True)
    a = p.parse_args()
    print(json.dumps(testa_restauracao(a.root, a.sources), indent=1))
