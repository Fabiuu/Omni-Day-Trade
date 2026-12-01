"""Rotacao do backup: mantem os ultimos 7 diarios + 4 semanais (v22x37u).

Decisao do usuario (canal dele): o Drive ja lotou uma vez, entao so ficam
7 backups diarios (o ultimo de cada um dos 7 dias UTC mais recentes) e 4
semanais (o ultimo de cada uma das 4 semanas ISO mais recentes ANTERIORES
a esses diarios). O resto dos backups do proprio app e apagado.

Travas (mesmas da retencao de 30 dias, reaproveitando suas funcoes):
- so apaga par com nome EXATO backup-<epoch>.enc / backup-<epoch>.manifest.json
  na pasta de backup, VERIFICADO (manifesto externo coerente + decifragem);
  qualquer outro arquivo do Drive nunca e tocado nem conta como backup;
- o backup mais recente PRECISA verificar, senao nada e apagado (a rotacao
  so roda depois do novo backup verificado e nunca remove a ultima copia
  restauravel); a copia preservada e revalidada antes de CADA unlink;
- idade vem do created_at do manifesto interno decifrado, nao do nome;
- sob file lock, sem symlink na pasta nem nos alvos.
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

from engine.ops.backup import _no_symlink_in_path, _password
from engine.ops.backup_retention import (_candidates, _revalidate_preserved,
                                         _verify_backup)
from engine.ops.filelock import file_lock
from engine.ops.linkguard import is_link

KEEP_DAILY = 7
KEEP_WEEKLY = 4


def _dia(ts):
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).date()


def _semana(ts):
    iso = _dia(ts).isocalendar()
    return (iso[0], iso[1])


def escolhe_mantidos(criados, *, keep_daily=KEEP_DAILY, keep_weekly=KEEP_WEEKLY):
    """criados: lista de (created_at, chave). Retorna o conjunto de chaves a
    manter. Puro (sem I/O) para ser testavel."""
    ordem = sorted(criados, key=lambda t: (t[0], str(t[1])), reverse=True)
    if not ordem:
        return set()
    mantidos = {ordem[0][1]}
    por_dia = {}
    for ts, ch in ordem:
        por_dia.setdefault(_dia(ts), (ts, ch))  # o mais novo de cada dia
    dias = sorted(por_dia, reverse=True)[:keep_daily]
    for d in dias:
        mantidos.add(por_dia[d][1])
    corte = dias[-1] if dias else None
    por_semana = {}
    for ts, ch in ordem:
        if corte is not None and _dia(ts) >= corte:
            continue  # ja coberto pelos diarios
        por_semana.setdefault(_semana(ts), (ts, ch))
    for sem in sorted(por_semana, reverse=True)[:keep_weekly]:
        mantidos.add(por_semana[sem][1])
    return mantidos


def rotaciona_backups(folder, *, now, keep_daily=KEEP_DAILY,
                      keep_weekly=KEEP_WEEKLY, apenas_relatorio=False,
                      escolhe=None):
    """apenas_relatorio=True (o dono 28/11): NAO apaga nada; lista em
    res['apagaria'] o que apagaria. Default False = comportamento antigo."""
    if type(now) is not int or now < 0:
        raise ValueError("clock inteiro UTC obrigatorio")
    f = _no_symlink_in_path(Path(folder))
    if not f.is_dir():
        raise ValueError("pasta de backup inexistente")
    with file_lock(str(f / ".retention.lock")):
        candidatos = _candidates(f)
        res = {"deleted": [], "kept": 0, "verified_newest": False,
               "pruned": False}
        if apenas_relatorio:
            res["apagaria"] = []
        if not candidatos:
            return res
        senha = _password()
        verificados = {}
        for enc in candidatos:
            criado = _verify_backup(enc, senha)
            if criado is not None:
                verificados[enc] = criado
        if candidatos[-1] not in verificados:
            raise ValueError("copia mais recente nao verificada: rotacao recusada")
        res["verified_newest"] = True
        ordem = sorted(verificados.items(), key=lambda kv: (kv[1], kv[0].name))
        mais_nova = ordem[-1][0]
        _pares = [(criado, enc) for enc, criado in ordem]
        if escolhe is not None:
            mantidos = escolhe(_pares)
        else:
            mantidos = escolhe_mantidos(
                _pares, keep_daily=keep_daily, keep_weekly=keep_weekly)
        for enc, _criado in ordem:
            if enc in mantidos or enc == mais_nova:
                continue
            alvo = _no_symlink_in_path(enc)
            if alvo.parent != f or is_link(alvo):
                continue
            man = enc.with_name(enc.name[:-len(".enc")] + ".manifest.json")
            if apenas_relatorio:
                res["apagaria"].append(alvo.name)
                if man.exists() and not is_link(man):
                    res["apagaria"].append(man.name)
                continue
            _revalidate_preserved(mais_nova, senha)
            alvo.unlink()
            res["deleted"].append(alvo.name)
            if man.exists() and not is_link(man):
                mres = _no_symlink_in_path(man)
                if mres.parent == f:
                    _revalidate_preserved(mais_nova, senha)
                    mres.unlink()
                    res["deleted"].append(mres.name)
        res["kept"] = len(verificados) - sum(
            1 for d in res["deleted"] if d.endswith(".enc"))
        res["pruned"] = bool(res["deleted"])
        return res
