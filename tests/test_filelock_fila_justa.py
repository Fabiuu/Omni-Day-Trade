"""file_lock: fila FIFO entre threads (sem fome) e trava Windows sem LK_LOCK."""
import os
import threading
import time
import pytest
from engine.ops import filelock as fl


def test_threads_entram_na_ordem_de_chegada(tmp_path):
    p = tmp_path / ".x.lock"
    ordem = []
    seg = fl.file_lock(p)
    seg.__enter__()                      # main segura
    ts = []
    for n in range(4):
        def w(n=n):
            with fl.file_lock(p):
                ordem.append(n)
        t = threading.Thread(target=w)
        t.start()
        ts.append(t)
        while fl._fila(str(p)).next < n + 2:   # n+1 esperando + o main
            time.sleep(0.001)
    seg.__exit__(None, None, None)
    for t in ts:
        t.join(5)
    assert ordem == [0, 1, 2, 3]


def test_quem_solta_e_repega_em_laco_nao_deixa_o_outro_com_fome(tmp_path):
    p = tmp_path / ".y.lock"
    feitos, parar = [], []

    def outro():
        while not parar:
            with fl.file_lock(p):
                feitos.append(1)
            time.sleep(0.001)
    t = threading.Thread(target=outro)
    t.start()
    t0 = time.monotonic()
    while len(feitos) < 3 and time.monotonic() - t0 < 10:
        with fl.file_lock(p):        # laco apertado, como report() em sequencia
            pass
    parar.append(1)
    t.join(5)
    assert len(feitos) >= 3


def test_reentrante_e_erro_libera_a_fila(tmp_path):
    p = tmp_path / ".z.lock"
    with fl.file_lock(p):
        with fl.file_lock(p):
            pass
    with pytest.raises(RuntimeError):
        with fl.file_lock(p):
            raise RuntimeError("x")
    with fl.file_lock(p):            # nao travou
        pass


def test_falha_ao_travar_libera_a_fila(tmp_path, monkeypatch):
    p = tmp_path / ".w.lock"
    monkeypatch.setattr(fl, "fcntl", None)
    monkeypatch.setattr(fl, "msvcrt", None)
    with pytest.raises(fl.FileLockError):
        fl.file_lock(p).__enter__()
    monkeypatch.undo()
    with fl.file_lock(p):
        pass


class _FakeMs:
    LK_NBLCK = 2

    def __init__(self, falhas):
        self.falhas, self.chamadas = falhas, 0

    def locking(self, fd, modo, n):
        self.chamadas += 1
        assert modo == self.LK_NBLCK and n == 1
        if self.falhas > 0:
            self.falhas -= 1
            raise PermissionError(13, "locked")


def test_trava_win_tenta_curto_ate_conseguir(tmp_path):
    fd = os.open(str(tmp_path / "l"), os.O_RDWR | os.O_CREAT)
    esperas = []
    ms = _FakeMs(3)
    fl._trava_win(ms, fd, sleep=esperas.append)
    os.close(fd)
    assert ms.chamadas == 4 and esperas == [0.005, 0.01, 0.02]


def test_trava_win_estoura_prazo_e_levanta(tmp_path):
    fd = os.open(str(tmp_path / "l"), os.O_RDWR | os.O_CREAT)
    rel = [0.0]

    def mono():
        return rel[0]

    def sleep(s):
        rel[0] += 10
    with pytest.raises(PermissionError):
        fl._trava_win(_FakeMs(99), fd, sleep=sleep, mono=mono, timeout_s=25)
    os.close(fd)


def test_stats_de_espera_p50_p99(tmp_path):
    antes = fl.lock_wait_stats()["total"]
    for _ in range(5):
        with fl.file_lock(tmp_path / ".s.lock"):
            pass
    st = fl.lock_wait_stats()
    assert st["total"] == antes + 5 and st["amostras"] >= 5
    assert st["p50_ms"] is not None and st["p99_ms"] >= st["p50_ms"]
    assert set(st) == {"amostras", "total", "p50_ms", "p99_ms", "max_ms", "acima_15s"}


def test_saude_expoe_espera_lock(tmp_path):
    from engine.data.saude_fontes import painel_saude
    with fl.file_lock(tmp_path / ".t.lock"):
        pass
    r = painel_saude(str(tmp_path), None)
    assert "espera_lock" in r and r["espera_lock"]["total"] >= 1
