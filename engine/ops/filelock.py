"""Lock de arquivo portável para seções críticas locais.

fcntl.flock no POSIX, msvcrt.locking no Windows; sem nenhum dos dois,
fail-closed (FileLockError), nunca segue sem lock. Reentrante NA MESMA
THREAD: um fluxo que já segura o lock pode chamar código que o pede de novo
(dreno aninhado no mesmo output) sem deadlock; threads e processos
diferentes SERIALIZAM de verdade."""
from __future__ import annotations

import os
import threading
import time

try:
    import fcntl  # POSIX
except ImportError:  # Windows não tem fcntl
    fcntl = None
if os.name == "nt":
    import msvcrt
else:
    msvcrt = None


class FileLockError(RuntimeError):
    """Sem mecanismo de lock nesta plataforma."""


_local = threading.local()


def _held() -> set:
    paths = getattr(_local, "paths", None)
    if paths is None:
        paths = set()
        _local.paths = paths
    return paths


class _Fila:
    """Fila FIFO (ticket) por caminho, so entre threads do mesmo processo.
    Sem ela, quem solta e pega o lock em laco (ex.: report() em sequencia)
    volta a frente de quem espera: no Windows, msvcrt.LK_LOCK so tenta de novo
    1 vez por segundo, entao o outro thread passa fome (destrave perdido)."""

    def __init__(self):
        self.cond = threading.Condition()
        self.next = 0
        self.serving = 0

    def entra(self) -> int:
        with self.cond:
            t = self.next
            self.next += 1
            while self.serving != t:
                self.cond.wait()
            return t

    def sai(self) -> None:
        with self.cond:
            self.serving += 1
            self.cond.notify_all()


_ESPERAS: list = []          # ultimas N esperas (s) por aquisicao, em memoria
_ESPERAS_MAX = 500
_ESPERA_STATE = {"n": 0, "max_s": 0.0, "ate_30s": 0}


def _registra_espera(dt: float) -> None:
    with _filas_guard:
        _ESPERAS.append(dt)
        if len(_ESPERAS) > _ESPERAS_MAX:
            del _ESPERAS[0]
        _ESPERA_STATE["n"] += 1
        if dt > _ESPERA_STATE["max_s"]:
            _ESPERA_STATE["max_s"] = dt
        if dt >= 15.0:
            _ESPERA_STATE["ate_30s"] += 1


def lock_wait_stats() -> dict:
    """Espera para obter o lock (fila + trava do SO) das ultimas 500
    aquisicoes: p50/p99/max em ms, total desde o inicio e quantas passaram de
    15 s (perto do prazo de 30 s do Windows). Sem caminho, sem segredo."""
    with _filas_guard:
        v = sorted(_ESPERAS)
        n_total, mx, longas = _ESPERA_STATE["n"], _ESPERA_STATE["max_s"], _ESPERA_STATE["ate_30s"]
    def pct(q):
        return round(v[min(len(v) - 1, int(q * len(v)))] * 1000, 2) if v else None
    return {"amostras": len(v), "total": n_total, "p50_ms": pct(0.50),
            "p99_ms": pct(0.99), "max_ms": round(mx * 1000, 2), "acima_15s": longas}


_filas: dict = {}
_filas_guard = threading.Lock()


def _fila(path: str) -> _Fila:
    with _filas_guard:
        f = _filas.get(path)
        if f is None:
            f = _filas[path] = _Fila()
        return f


LOCK_WIN_TIMEOUT_S = 30.0


def _trava_win(msvcrt_mod, fd, *, sleep=time.sleep, mono=time.monotonic,
               timeout_s=LOCK_WIN_TIMEOUT_S, jitter=False, rand=None):
    """Windows: LK_NBLCK em laco curto (5ms ate 50ms) em vez de LK_LOCK (que
    espera 1s entre tentativas e desiste em ~10s). Mesmo erro (OSError) ao
    estourar o prazo: nunca segue sem lock. jitter=False (padrao) mantem o
    comportamento exato; jitter=True soma 0-100% a cada espera para
    dessincronizar processos disputando o mesmo arquivo (so pc_cloud_bridge)."""
    if jitter and rand is None:
        import random
        rand = random.random
    fim = mono() + timeout_s
    espera = 0.005
    while True:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt_mod.locking(fd, msvcrt_mod.LK_NBLCK, 1)
            return
        except OSError:
            if mono() >= fim:
                raise
            sleep(espera * (1.0 + rand()) if jitter else espera)
            espera = min(espera * 2, 0.05)


class file_lock:
    """Context manager: with file_lock(path): ... (seção crítica)."""

    def __init__(self, path):
        self.path = str(path)
        self.fd = None
        self.reentrant = False
        self.fila = None

    def __enter__(self):
        if self.path in _held():
            self.reentrant = True
            return self
        self.fila = _fila(self.path)
        _t0 = time.monotonic()
        self.fila.entra()
        try:
            self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
            if fcntl is not None:
                fcntl.flock(self.fd, fcntl.LOCK_EX)
            elif msvcrt is not None:
                _trava_win(msvcrt, self.fd)
            else:
                os.close(self.fd)
                self.fd = None
                raise FileLockError("lock_unavailable")
        except BaseException:
            if self.fd is not None:
                try:
                    os.close(self.fd)
                except OSError:
                    pass
                self.fd = None
            self.fila.sai()
            self.fila = None
            raise
        _registra_espera(time.monotonic() - _t0)
        _held().add(self.path)
        return self

    def __exit__(self, *exc):
        if self.reentrant:
            return False
        _held().discard(self.path)
        try:
            if fcntl is not None:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            elif msvcrt is not None:
                os.lseek(self.fd, 0, os.SEEK_SET)
                msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(self.fd)
            if self.fila is not None:
                self.fila.sai()
                self.fila = None
        return False
