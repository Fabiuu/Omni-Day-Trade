"""Agendamento diário de backup: marca 0600, fail-closed, sem retenção."""
import os
import stat
import sys

import pytest

from engine.ops.backup_schedule import due_for_daily, mark_done

D1 = 1_794_096_000   # 2026-11-08 00:00 UTC
D0 = D1 - 86_400     # 2026-11-07


def test_sem_marca_e_devido(tmp_path):
    assert due_for_daily(tmp_path / "m", now=D1) is True


def test_ciclo_diario(tmp_path):
    m = tmp_path / "m"
    mark_done(m, now=D0)
    assert due_for_daily(m, now=D0) is False       # mesmo dia: não repete
    assert due_for_daily(m, now=D0 + 3_600) is False
    assert due_for_daily(m, now=D1) is True        # virou o dia: devido
    # POSIX exige 0600; Windows não tem bits POSIX e reporta 0666
    esperado = 0o666 if sys.platform == "win32" else 0o600
    assert stat.S_IMODE(m.stat().st_mode) == esperado
    assert not (tmp_path / "m.tmp").exists()


def test_marca_corrompida_fail_closed(tmp_path):
    m = tmp_path / "m"
    for ruim in ("lixo", '{"version": 99}', '{"version": 1, "day": 5}', "[]"):
        m.write_text(ruim)
        with pytest.raises(ValueError, match="corrompida"):
            due_for_daily(m, now=D1)


def test_clock_validado(tmp_path):
    with pytest.raises(ValueError):
        due_for_daily(tmp_path / "m", now=1.5)
    with pytest.raises(ValueError):
        mark_done(tmp_path / "m", now=-1)
