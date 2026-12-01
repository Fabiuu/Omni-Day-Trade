# v22x36f (Driver 11:47, anomalia RC 4294967295): exit code NORMALIZADO
# (signed + nome do sinal) e tail do faulthandler fresco junto do motivo
# no evento 'crash' do launcher; runner despeja a pilha Python de crash
# duro em crash-faulthandler.log.
import os
import time
import types

import scripts.launcher_demo_continuo as launcher


def test_rc_signed_normaliza_unsigned_windows():
    assert launcher._rc_signed(4294967295) == -1
    assert launcher._rc_signed(0) == 0
    assert launcher._rc_signed(6) == 6
    assert launcher._rc_signed(128) == 128
    assert launcher._rc_signed(None) is None
    assert launcher._rc_signed(True) is True


def test_rc_sinal_nomeia_sinal_posix():
    assert launcher._rc_sinal(-15) == 'SIGTERM'
    assert launcher._rc_sinal(-9) == 'SIGKILL'
    assert launcher._rc_sinal(0) is None
    assert launcher._rc_sinal(6) is None
    assert launcher._rc_sinal(None) is None


def test_faulthandler_tail_so_quando_fresco(tmp_path):
    cfg = types.SimpleNamespace(work_root=str(tmp_path))
    assert launcher._faulthandler_tail(cfg, 0) is None  # ausente
    p = tmp_path / 'crash-faulthandler.log'
    p.write_text('x' * 2000, encoding='utf-8')
    agora = time.time()
    tail = launcher._faulthandler_tail(cfg, agora - 10, limite=800)
    assert tail is not None and len(tail) == 800  # tail limitado
    os.utime(p, (agora - 500, agora - 500))
    assert launcher._faulthandler_tail(cfg, agora - 10) is None  # velho
