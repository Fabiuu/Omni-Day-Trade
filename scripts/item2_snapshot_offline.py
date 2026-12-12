"""Empacota uma copia SQLite destacada do ensaio DEMO; nao coleta o journal.

O SHA esperado vem da entrega aprovada da copia. Nao e atestado de origem
ou de modo DEMO: o operador deve confirmar ambos antes de usar o par.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from engine.ops.backup_durable import PairStateUnknown, publish_file_with_marker
from engine.ops.linkguard import is_link

NOME_COPIA = 'entrada-destacada.sqlite'
# Contrato consumido pelo roteiro de export do item 2.
MANIFEST_VERSION = 1
MAX_VERIFY_BYTES = 2 * 1024**3
_VERIFIED_SQLITE = 'sqlite_integrity_ok+sha256'
_MAX_BLOCO = 1024**2


def sha256(path):
    with path.open('rb') as entrada:
        return hashlib.file_digest(entrada, 'sha256').hexdigest()


def _sem_redirecionamento(path):
    if any(is_link(p) for p in (path, *path.parents)):
        raise ValueError('caminho redirecionado nao permitido')


def _entrada(staging):
    _sem_redirecionamento(staging)
    db = staging / NOME_COPIA
    _sem_redirecionamento(db)
    if not db.is_file() or db.stat().st_nlink != 1:
        raise ValueError('copia destacada ausente ou nao exclusiva')
    if any(db.with_name(db.name + suf).exists() or is_link(db.with_name(db.name + suf))
           for suf in ('-wal', '-shm', '-journal')):
        raise ValueError('copia acompanhada de sidecar; nao foi empacotada')
    if not 0 < db.stat().st_size <= MAX_VERIFY_BYTES:
        raise ValueError('tamanho invalido da copia')
    return db


def _copia_verificada(origem, destino, esperado):
    h = hashlib.sha256()
    with origem.open('rb') as ent, destino.open('xb') as sai:
        total = 0
        while bloco := ent.read(_MAX_BLOCO):
            total += len(bloco)
            if total > MAX_VERIFY_BYTES:
                raise ValueError('tamanho invalido da copia')
            h.update(bloco)
            sai.write(bloco)
    if h.hexdigest() != esperado:
        raise ValueError('SHA256 da copia destacada diverge')
    return total


def _valida_sqlite(privado):
    try:
        with closing(sqlite3.connect(privado.as_uri() + '?mode=ro&immutable=1', uri=True)) as conn:
            if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise ValueError('SQLite invalido ou corrompido')
            disponiveis = {nome for (nome,) in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table'")}
            if not {'journal', 'orders', 'signals', 'decisions'} <= disponiveis:
                raise ValueError('SQLite sem tabelas do medidor')
    except sqlite3.Error:
        raise ValueError('SQLite invalido ou corrompido') from None


def _ensaio_em_utc(horario):
    if not isinstance(horario, str) or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-][0-9]{2}:[0-9]{2})',
            horario):
        raise ValueError('horario do ensaio exige data, segundos e fuso explicito')
    try:
        return datetime.fromisoformat(horario).astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
    except (OverflowError, ValueError):
        raise ValueError('horario do ensaio invalido') from None


def _json_canonico(meta):
    return json.dumps(meta, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')


def sha256_par(meta):
    """Vincula metadados e gzip pelo campo sha256, sem calcular hash autorreferente."""
    return hashlib.sha256(_json_canonico({k: v for k, v in meta.items() if k != 'sha256_par'})).hexdigest()


def _estado(db):
    s = db.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


def gera(staging, saida, sha256_esperado, horario_ensaio):
    """Usa staging reservado, e cria um diretorio de saida novo sem reaproveitar par."""
    if not isinstance(sha256_esperado, str) or not re.fullmatch(r'[0-9a-f]{64}', sha256_esperado):
        raise ValueError('SHA256 esperado invalido')
    ensaio_utc = _ensaio_em_utc(horario_ensaio)
    staging, saida = Path(staging).absolute(), Path(saida).absolute()
    _sem_redirecionamento(saida)
    if saida.exists():
        raise FileExistsError('diretorio de saida ja existe')
    db = _entrada(staging)
    estado_origem = _estado(db)
    with tempfile.TemporaryDirectory(prefix='item2-', dir=saida.parent) as privado:
        pasta = Path(privado)
        copia = pasta / 'validar.sqlite'
        tamanho = _copia_verificada(db, copia, sha256_esperado)
        _valida_sqlite(copia)
        compactado = pasta / 'snapshot.part'
        with (copia.open('rb') as ent, compactado.open('xb') as bruto,
              gzip.GzipFile(filename='', fileobj=bruto, mode='wb', mtime=0) as gz):
            while bloco := ent.read(_MAX_BLOCO):
                gz.write(bloco)
        with gzip.open(compactado, 'rb') as gz:
            if hashlib.file_digest(gz, 'sha256').hexdigest() != sha256_esperado:
                raise ValueError('SHA256 da expansao de verificacao diverge')
        hash_gzip = sha256(compactado)
        _entrada(staging)
        if (_estado(db) != estado_origem or sha256(db) != sha256_esperado
                or _estado(db) != estado_origem):
            raise ValueError('origem mudou (metadados ou SHA256); nada publicado')
        stamp = datetime.now(UTC).strftime('%Y%m%d_%H%M%S_%f')
        saida.mkdir(mode=stat.S_IRWXU)
        par = saida / f'backup_{stamp}.db.gz'
        meta = {'version': MANIFEST_VERSION, 'file': par.name, 'format': 'db',
                'bytes': compactado.stat().st_size, 'raw_bytes': tamanho,
                'sha256': hash_gzip, 'created_utc': stamp,
                'sha256_origem': sha256_esperado, 'ensaio_utc': ensaio_utc,
                'verified': _VERIFIED_SQLITE}
        meta['sha256_par'] = sha256_par(meta)
        if not publish_file_with_marker(compactado, par, par.with_name(par.name + '.manifest.json'),
                                        _json_canonico(meta)):
            raise FileExistsError('par de saida ja existe')
        return par


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--staging', required=True, type=Path)
    p.add_argument('--saida', required=True, type=Path)
    p.add_argument('--sha256-copia', required=True)
    p.add_argument('--horario-ensaio', required=True, help='horario confirmado do fechamento, ISO 8601 com fuso')
    args = p.parse_args(argv)
    try:
        par = gera(args.staging, args.saida, args.sha256_copia, args.horario_ensaio)
    except PairStateUnknown:
        print('Publicacao incerta: nao consuma o par nem repita automaticamente.', file=sys.stderr)
        return 1
    except (ValueError, OSError):
        print('Snapshot nao publicado com sucesso. Confira copia, SHA e destino; nao consuma par incompleto.',
              file=sys.stderr)
        return 1
    print(f'Par local publicado: {par.name} e manifesto. Confirme o vinculo ao ensaio antes do export.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
