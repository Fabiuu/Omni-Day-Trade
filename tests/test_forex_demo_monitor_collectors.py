"""Testes dos coletores do monitor aceite 5 (/proc + selecao; Windows indisponivel no Linux)."""
import os
import sys

import pytest

from engine.application.forex_demo_monitor_collectors import (
    ProcCollector,
    WindowsCtypesCollector,
    select_collector,
    wall_cpu_pct,
)


def test_wall_cpu_pct_ok():
    assert wall_cpu_pct(prev_cpu_s=1.0, curr_cpu_s=2.5,
                        delta_wall_s=10.0) == 15.0
    assert wall_cpu_pct(prev_cpu_s=0, curr_cpu_s=0, delta_wall_s=5) == 0.0


def test_wall_cpu_pct_strict_and_deltas():
    for bad in (True, '1', None):
        with pytest.raises(ValueError):
            wall_cpu_pct(prev_cpu_s=bad, curr_cpu_s=1.0, delta_wall_s=1.0)
    with pytest.raises(ValueError):
        wall_cpu_pct(prev_cpu_s=1.0, curr_cpu_s=2.0, delta_wall_s=0.0)
    with pytest.raises(ValueError):
        wall_cpu_pct(prev_cpu_s=2.0, curr_cpu_s=1.0, delta_wall_s=1.0)


def test_select_collector_names():
    assert type(select_collector('proc')) is ProcCollector
    assert type(select_collector()) is (
        WindowsCtypesCollector if sys.platform == 'win32' else ProcCollector)
    with pytest.raises(ValueError):
        select_collector('bogus')
    with pytest.raises(ValueError):
        select_collector(123)


@pytest.mark.skipif(sys.platform == 'win32', reason='linux apenas')
def test_windows_collector_unavailable_on_linux():
    with pytest.raises(ValueError):
        select_collector('windows')
    with pytest.raises(ValueError):
        WindowsCtypesCollector()


@pytest.mark.skipif(sys.platform == 'win32', reason='/proc ausente no Windows')
def test_proc_collector_machine_mem():
    pct = ProcCollector().machine_mem_pct()
    assert 0.0 < pct < 100.0


@pytest.mark.skipif(sys.platform == 'win32', reason='/proc ausente no Windows')
def test_proc_collector_process_sample_self():
    c = ProcCollector()
    s1 = c.process_sample(os.getpid())
    assert s1['state'] == 'ok'
    assert s1['rss_mb'] > 0.0
    assert s1['cpu_pct'] is None
    s2 = c.process_sample(os.getpid())
    # resolucao de jiffies pode dar delta_total == 0 entre leituras coladas:
    # cpu_pct fica None (sem leitura) em vez de erro
    assert s2['cpu_pct'] is None or s2['cpu_pct'] >= 0.0
    import time as _t
    _t.sleep(0.05)
    s3 = c.process_sample(os.getpid())
    assert s3['cpu_pct'] is not None and s3['cpu_pct'] >= 0.0


@pytest.mark.skipif(sys.platform == 'win32', reason='/proc ausente no Windows')
def test_proc_collector_gone_pid():
    with pytest.raises(FileNotFoundError):
        ProcCollector().process_sample(99999999)
    with pytest.raises(ValueError):
        ProcCollector().process_sample(True)
    with pytest.raises(ValueError):
        ProcCollector().process_sample(-1)
