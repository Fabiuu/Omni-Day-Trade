"""Falha de writer/leitor de memoria e licao: nunca some em silencio.

Os writers de memoria continuam fail-open (a coleta e a ordem nao caem por
causa deles), mas toda falha engolida passa por aqui: log de erro com o
motivo, contador por writer (visivel no cycle-log/pulso) e alerta quando o
contador sobe. HALT NAO e decidido aqui: so onde ja e regra (ordem/receipt).
Apenas biblioteca padrao; seguro de importar de dentro de um except.
"""
from __future__ import annotations

import logging
import threading
import time

_LOG = logging.getLogger('omni.memoria')
_TRAVA = threading.Lock()
_CONTADORES: dict = {}
_ULTIMO_LOG: dict = {}
_ULTIMO_MOTIVO: dict = {}
LOG_INTERVALO_S = 60.0


def motivo_de(exc) -> str:
    """Motivo curto e sem dados sensiveis: tipo da excecao + mensagem curta."""
    if isinstance(exc, BaseException):
        txt = str(exc).replace('\n', ' ')[:160]
        return type(exc).__name__ + (': ' + txt if txt else '')
    return str(exc).replace('\n', ' ')[:160]


def registra_falha(writer: str, exc=None, *, agora=None) -> int:
    """Conta a falha do `writer`, loga o erro (no maximo 1 log por writer e
    motivo a cada LOG_INTERVALO_S; o contador conta todas). Devolve o total
    do writer. Nunca levanta."""
    try:
        writer = str(writer)
        motivo = motivo_de(exc) if exc is not None else 'sem_motivo'
        t = time.monotonic() if agora is None else float(agora)
        with _TRAVA:
            total = _CONTADORES.get(writer, 0) + 1
            _CONTADORES[writer] = total
            chave = (writer, motivo)
            ultimo = _ULTIMO_LOG.get(chave)
            _ULTIMO_MOTIVO[writer] = motivo
            loga = ultimo is None or t - ultimo >= LOG_INTERVALO_S
            if loga:
                _ULTIMO_LOG[chave] = t
        if loga:
            _LOG.error('memoria_falha writer=%s total=%d motivo=%s',
                       writer, total, motivo)
        return total
    except Exception:
        return 0


def contadores() -> dict:
    """Copia {writer: total} das falhas desde o inicio do processo."""
    with _TRAVA:
        return dict(_CONTADORES)


def ultimos_motivos() -> dict:
    with _TRAVA:
        return dict(_ULTIMO_MOTIVO)


def subiram(anterior: dict) -> dict:
    """Writers cujo contador subiu em relacao a `anterior` ({writer: total}):
    devolve {writer: aumento}. Serve de alerta no pulso/cycle-log."""
    ant = anterior if isinstance(anterior, dict) else {}
    atual = contadores()
    return {w: n - ant.get(w, 0) for w, n in atual.items()
            if n > ant.get(w, 0)}


def reinicia_para_teste() -> None:
    with _TRAVA:
        _CONTADORES.clear()
        _ULTIMO_LOG.clear()
        _ULTIMO_MOTIVO.clear()
