"""Guarda de espaco do backup (sem apagar nada).

Limita SO o armazenamento dos backups: teto em MB para a soma dos
arquivos backup-*.enc e manifest nas pastas de backup, e margem minima
de disco livre. Ao atingir o limite, o agendador do backup suspende
SOMENTE novos backups e avisa. Nunca apaga, nunca toca no robo.
Desligado (sem as envs) = comportamento legado. Imports leves.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from engine.ops.linkguard import is_link

ENV_TETO = 'ODT_BACKUP_TETO_MB'
ENV_MARGEM = 'ODT_BACKUP_MARGEM_LIVRE_MB'
AVISO_FRACAO = 0.8
_MB = 1024 * 1024


def _mb(env, nome):
    bruto = env.get(nome)
    if bruto is None or bruto == '':
        return None
    try:
        v = float(bruto)
    except ValueError:
        return None
    return v if v > 0 else None


def _uso(pastas):
    total, maior = 0, 0
    for pasta in pastas:
        p = Path(pasta)
        try:
            itens = list(p.iterdir())
        except OSError:
            continue
        for f in itens:
            n = f.name
            if not (n.startswith('backup-') and (n.endswith('.enc')
                                                 or n.endswith('.manifest.json'))):
                continue
            try:
                if is_link(f) or not f.is_file():
                    continue
                s = f.stat().st_size
            except OSError:
                continue
            total += s
            if n.endswith('.enc'):
                maior = max(maior, s)
    return total, maior


def avalia(pastas, *, env=None, livre_bytes=None):
    """-> dict(estado, motivo, usado_mb, proximo_mb, teto_mb, livre_mb).
    estado: 'desligado' | 'ok' | 'aviso' | 'suspenso'. So 'suspenso' bloqueia."""
    e = os.environ if env is None else env
    teto, margem = _mb(e, ENV_TETO), _mb(e, ENV_MARGEM)
    if teto is None and margem is None:
        return dict(estado='desligado', motivo=None, usado_mb=None,
                    proximo_mb=None, teto_mb=None, livre_mb=None)
    usado, maior = _uso(pastas)
    if livre_bytes is None:
        base = next((Path(p) for p in pastas if Path(p).exists()), Path('.'))
        try:
            livre_bytes = shutil.disk_usage(str(base)).free
        except OSError:
            livre_bytes = None
    r = dict(estado='ok', motivo=None, usado_mb=round(usado / _MB, 1),
             proximo_mb=round(maior / _MB, 1), teto_mb=teto,
             livre_mb=None if livre_bytes is None else round(livre_bytes / _MB, 1))
    if teto is not None and (usado + maior) / _MB > teto:
        r.update(estado='suspenso', motivo='teto_de_backups')
    elif margem is not None and (livre_bytes is None
                                 or (livre_bytes - maior) / _MB < margem):
        r.update(estado='suspenso', motivo='margem_de_disco_livre')
    elif teto is not None and (usado + maior) / _MB > teto * AVISO_FRACAO:
        r.update(estado='aviso', motivo='perto_do_teto')
    return r
