"""Rotacao 24 horarias + 7 diarias (decisão registrada).

Mantem os 24 backups mais recentes (os horarios) e o ultimo backup de cada um
dos 7 dias UTC mais recentes. O resto, so dentro da pasta de backup do proprio
Omni, e apagado do mais antigo para o mais novo. Reaproveita as travas de
rotaciona_backups: so pares backup-<epoch>.enc verificados na pasta, nunca o
mais recente nem o unico restore valido, sem symlink, sob file lock.
Opt-in por ODT_ROTACAO_24H_7D=1 (OFF = rotacao legada)."""
from __future__ import annotations

import datetime as _dt

from engine.ops.backup_rotacao import rotaciona_backups

KEEP_HOURLY = 24
KEEP_DAILY = 7
ENV_FLAG = "ODT_ROTACAO_24H_7D"


def ligada(env=None):
    import os
    e = os.environ if env is None else env
    return e.get(ENV_FLAG) == "1"


def _dia(ts):
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).date()


def escolhe_24h_7d(criados, *, keep_hourly=KEEP_HOURLY, keep_daily=KEEP_DAILY):
    """criados: lista de (created_at, chave). Puro. Devolve o conjunto de
    chaves a manter."""
    ordem = sorted(criados, key=lambda t: (t[0], str(t[1])), reverse=True)
    if not ordem:
        return set()
    mantidos = {ch for _ts, ch in ordem[:keep_hourly]}
    por_dia = {}
    for ts, ch in ordem:
        por_dia.setdefault(_dia(ts), ch)  # o mais novo de cada dia
    for d in sorted(por_dia, reverse=True)[:keep_daily]:
        mantidos.add(por_dia[d])
    return mantidos


def rotaciona_24h_7d(folder, *, now, apenas_relatorio=False,
                     keep_hourly=KEEP_HOURLY, keep_daily=KEEP_DAILY):
    def _esc(pares):
        return escolhe_24h_7d(pares, keep_hourly=keep_hourly,
                              keep_daily=keep_daily)
    return rotaciona_backups(folder, now=now, apenas_relatorio=apenas_relatorio,
                             escolhe=_esc)
