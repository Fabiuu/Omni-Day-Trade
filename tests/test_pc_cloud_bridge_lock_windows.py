"""LocalQueue no Windows: o lock usa LK_NBLCK em laco curto, nunca LK_LOCK."""
import sys
import types

import pytest

import engine.bridge.pc_cloud_bridge as B


class _FakeMsvcrt(types.SimpleNamespace):
    pass


def _fake(falhas):
    chamadas = []

    def locking(fd, modo, n):
        chamadas.append(modo)
        if modo == 2 and falhas[0] > 0:  # LK_NBLCK
            falhas[0] -= 1
            raise OSError('ocupado')
    return _FakeMsvcrt(LK_LOCK=1, LK_NBLCK=2, LK_UNLCK=0, locking=locking), chamadas


def _sem_espera(monkeypatch, relogio_rapido=False):
    # _trava_win amarra sleep/monotonic como defaults: troca a funcao inteira
    import engine.ops.filelock as FL
    real = FL._trava_win
    t = iter(range(0, 10 ** 6, 20))
    kw = {'sleep': lambda s: None}
    if relogio_rapido:
        kw['mono'] = lambda: next(t)
    monkeypatch.setattr(FL, '_trava_win',
                        lambda m, fd, **k: real(m, fd, **kw))


def test_windows_usa_nblck_e_espera_sem_lk_lock(tmp_path, monkeypatch):
    fake, chamadas = _fake([3])
    monkeypatch.setattr(B, 'fcntl', None)
    monkeypatch.setitem(sys.modules, 'msvcrt', fake)
    _sem_espera(monkeypatch)
    q = B.LocalQueue(tmp_path)
    with q._locked(q):
        pass
    assert 1 not in chamadas          # LK_LOCK nunca
    assert chamadas.count(2) == 4     # 3 recusas + 1 sucesso
    assert chamadas[-1] == 0          # unlock no fim


def test_windows_estouro_do_prazo_sobe_oserror(tmp_path, monkeypatch):
    fake, chamadas = _fake([10 ** 6])
    monkeypatch.setattr(B, 'fcntl', None)
    monkeypatch.setitem(sys.modules, 'msvcrt', fake)
    _sem_espera(monkeypatch, relogio_rapido=True)
    q = B.LocalQueue(tmp_path)
    with pytest.raises(OSError):
        with q._locked(q):
            pass
