"""jitter opcional do _trava_win: desligado = identico; ligado so no bridge."""
import re
from pathlib import Path

import pytest

from engine.ops.filelock import _trava_win

RAIZ = Path(__file__).resolve().parents[1]


class _M:
    LK_NBLCK = 1

    def __init__(self, falhas):
        self.falhas = falhas

    def locking(self, fd, modo, n):
        if self.falhas > 0:
            self.falhas -= 1
            raise OSError('busy')


def _roda(falhas, **kw):
    dormiu = []
    import os
    import tempfile
    fd, nome = tempfile.mkstemp()
    try:
        _trava_win(_M(falhas), fd, sleep=dormiu.append, **kw)
    finally:
        os.close(fd)
        os.unlink(nome)
    return dormiu


def test_padrao_sem_jitter_esperas_exatas():
    assert _roda(4) == [0.005, 0.01, 0.02, 0.04]


def test_jitter_soma_ate_100_por_cento():
    d = _roda(3, jitter=True, rand=lambda: 0.5)
    assert d == pytest.approx([0.0075, 0.015, 0.03])


def test_jitter_rand_zero_igual_ao_padrao():
    assert _roda(3, jitter=True, rand=lambda: 0.0) == [0.005, 0.01, 0.02]


def test_jitter_com_random_real_fica_na_faixa():
    d = _roda(6, jitter=True)
    base = [0.005, 0.01, 0.02, 0.04, 0.05, 0.05]
    assert all(b <= x <= 2 * b for x, b in zip(d, base))


def test_so_o_bridge_liga_o_jitter():
    achou = []
    for p in list((RAIZ / 'engine').rglob('*.py')) + list(
            (RAIZ / 'scripts').rglob('*.py')):
        if p.name == 'filelock.py':
            continue
        for m in re.finditer(r'_trava_win\(.*\)', p.read_text('utf-8')):
            achou.append((p.name, 'jitter=True' in m.group(0)))
    assert ('pc_cloud_bridge.py', True) in achou
    assert all(j for n, j in achou if n == 'pc_cloud_bridge.py')
    assert not [n for n, j in achou if j and n != 'pc_cloud_bridge.py']
