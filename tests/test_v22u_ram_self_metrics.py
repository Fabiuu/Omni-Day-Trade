"""v22u (assistente item 3): medidor RAM in-process do runner, 60s,
sem spawn de processo; supervisores PowerShell com cadencia de 60s.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))

import aceite_1_live_demo as aceite  # noqa: E402

HOST = Path(__file__).resolve().parent.parent / 'ops' / 'host'


def test_ram_self_kb_positivo():
    # POSIX (/proc/self/statm) ou Win (psapi): medida real > 0
    kb = aceite._ram_self_kb()
    assert type(kb) is int and kb > 0


def test_ram_self_amostra_grava_csv(tmp_path):
    kb = aceite._ram_self_amostra(tmp_path, utc=lambda: 1795400000.0)
    assert kb and kb > 0
    csv = (tmp_path / 'runner-ram-metrics.csv').read_text(encoding='utf-8')
    linhas = csv.strip().split('\n')
    assert linhas[0] == 'ts_epoch,pid,ws_mb'
    ts, pid, ws = linhas[1].split(',')
    assert ts == '1795400000'
    assert int(pid) == os.getpid()
    assert float(ws) == round(kb / 1024.0, 1)


def test_ram_self_amostra_append_sem_duplicar_header(tmp_path):
    aceite._ram_self_amostra(tmp_path, utc=lambda: 1795400000.0)
    aceite._ram_self_amostra(tmp_path, utc=lambda: 1795400060.0)
    csv = (tmp_path / 'runner-ram-metrics.csv').read_text(encoding='utf-8')
    linhas = csv.strip().split('\n')
    assert len(linhas) == 3
    assert linhas.count('ts_epoch,pid,ws_mb') == 1


def test_supervisores_ps1_metricas_60s_sem_spawn_por_amostra():
    for nome in ('supvervisao_ensaio5.ps1', 'supervisor_producao.ps1'):
        src = (HOST / nome).read_text(encoding='utf-8')
        assert '$lastMetrics' in src, nome
        assert 'TotalSeconds -ge 60' in src, nome
        # Write-SupMetrics ficou DENTRO do guard de 60s (nao mais solto
        # no corpo do loop de 2s)
        guard = src.index('TotalSeconds -ge 60')
        write = src.index('Write-SupMetrics', guard)
        fechamento = src.index('$lastMetrics = [DateTime]::UtcNow', write)
        assert guard < write < fechamento, nome
