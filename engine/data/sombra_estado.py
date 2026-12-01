"""Persistencia do estado de SOMBRA do 3B (regra 20): par×hora
(item 3) e, no futuro, demais decisoes em observacao. Um JSON atomico
por work_root (<work_root>/sombra/estado.json); leitura fail-closed
(ausente/corrompido/estrutura errada = estado vazio, NUNCA quebra o
ciclo); escrita atomica (tmp + os.replace), sem seguir symlink.

NADA aqui trava compra: e o livro-caixa das decisoes em sombra ate a
promocao pela regra 20 (>=100 ops comparaveis +2pp, manual, so DEMO).
"""
import json
import math
import os
import tempfile
from pathlib import Path

from engine.ops.linkguard import is_link

_PASTA = 'sombra'
_ARQ = 'estado.json'
_MAX_BYTES = 262144

_VERSAO = 1


def _caminho(work_root):
    return Path(work_root) / _PASTA / _ARQ


def _estado_vazio():
    return {'versao': _VERSAO, 'par_hora': {}, 'atualizado_em': None}


def carregar(work_root):
    """Estado de sombra; qualquer problema = estado vazio (fail-closed)."""
    try:
        p = _caminho(work_root)
        if is_link(p) or not p.is_file() or p.stat().st_size > _MAX_BYTES:
            return _estado_vazio()
        d = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return _estado_vazio()
    if type(d) is not dict or d.get('versao') != _VERSAO \
            or type(d.get('par_hora')) is not dict:
        return _estado_vazio()
    return {'versao': _VERSAO, 'par_hora': d['par_hora'],
            'atualizado_em': (d.get('atualizado_em')
                              if type(d.get('atualizado_em')) is int
                              else None)}


def gravar(work_root, estado, *, agora):
    """Grava atomico. Valida a estrutura antes (fail-closed ValueError).
    Retorna True; nunca grava nada alem do estado validado."""
    if type(estado) is not dict or type(estado.get('par_hora')) is not dict:
        raise ValueError('estado invalido')
    if type(agora) not in (int, float) or isinstance(agora, bool) \
            or not math.isfinite(float(agora)):
        raise ValueError('agora invalido')
    for chave, reg in estado['par_hora'].items():
        if type(chave) is not str or type(reg) is not dict:
            raise ValueError('registro par_hora invalido')
    doc = {'versao': _VERSAO, 'par_hora': dict(estado['par_hora']),
           'atualizado_em': int(agora)}
    p = _caminho(work_root)
    pasta = p.parent
    if is_link(pasta) or is_link(p):
        raise ValueError('symlink_forbidden')
    pasta.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(pasta), prefix='.sombra-',
                               suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(doc, fh, ensure_ascii=True, indent=1)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


def fundir_par_hora(work_root, sugeridos, *, agora):
    """Atalho: carrega, aplica par_hora_bloqueio.fundir (tighten-only) e
    grava. Retorna o NOVO estado de par_hora."""
    from engine.data import par_hora_bloqueio
    est = carregar(work_root)
    novo = par_hora_bloqueio.fundir(est['par_hora'], sugeridos, agora=agora)
    est['par_hora'] = novo
    gravar(work_root, est, agora=agora)
    return novo
