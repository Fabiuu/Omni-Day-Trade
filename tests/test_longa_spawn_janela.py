"""Janela absoluta do spawn, delta de reconexoes e coleta Windows real."""
import json
import os
import sqlite3
from ctypes import wintypes
import ctypes
from pathlib import Path

import pytest

from scripts.evidencia_harness import longa_demo_windows as roteiro


class _ProcVivo:
    """Filho que nunca termina sozinho; registra terminate."""
    def __init__(self, cmd, cwd=None):
        self.cmd = cmd
        self.pid = 4321
        self._handle = 0
        self.rc = None
        self.terminado = False

    def poll(self):
        return self.rc

    def terminate(self):
        self.terminado = True
        self.rc = 1

    def wait(self, timeout=None):
        return self.rc


def _relogio(t0):
    r = {'t': t0}
    return (lambda: r['t']), (lambda s: r.__setitem__('t', r['t'] + s))


def test_spawn_espera_o_inicio_da_janela():
    agora, dormir = _relogio(1000.0)
    criado = {}

    def popen(cmd, cwd=None):
        criado['t'] = agora()
        p = _ProcVivo(cmd, cwd)
        p.rc = 0  # termina na hora
        return p

    spawn = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root='w', db_path='d',
        service='s', username='u', pin='VRTC1', llm_service='',
        llm_username='', stop_port=49999, agora=agora, dormir=dormir,
        popen=popen)
    fim = 1000.0 + 3600 + 210 * 60
    rc, met = spawn('A', fim)
    assert rc == 0
    assert criado['t'] == 1000.0 + 3600  # inicio = fim - 210min, nao antes


def test_spawn_impoe_fim_da_janela_com_encerramento():
    agora, dormir = _relogio(0.0)
    proc = None

    def popen(cmd, cwd=None):
        nonlocal proc
        proc = _ProcVivo(cmd, cwd)  # nunca termina (rc None)
        return proc

    spawn = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root='w', db_path='d',
        service='s', username='u', pin='VRTC1', llm_service='',
        llm_username='', stop_port=49999, agora=agora, dormir=dormir,
        popen=popen)
    fim = 210 * 60
    rc, met = spawn('A', fim)
    assert rc != 0 and proc.terminado


def test_sem_amostra_valida_nao_reporta_zero(tmp_path):
    agora, dormir = _relogio(0.0)

    def popen(cmd, cwd=None):
        p = _ProcVivo(cmd, cwd)
        p.rc = 0
        return p

    spawn = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path='d', service='s', username='u', pin='VRTC1',
        llm_service='', llm_username='', stop_port=49999, agora=agora,
        dormir=dormir, popen=popen,
        mem_cpu=lambda pid, handle=None: (None, None))
    rc, met = spawn('A', 210 * 60)
    assert rc == 0
    assert 'ram_pico_mb' not in met and 'cpu_pico_pct' not in met


def test_windows_struct_no_offset_certo():
    """k32 falso preenche uma struct no layout REAL do Windows; se o nosso
    offset do PeakWorkingSetSize estiver errado, le o campo vizinho."""
    class PMC_REAL(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD),
                    ('PageFaultCount', wintypes.DWORD),
                    ('PeakWorkingSetSize', ctypes.c_size_t),
                    ('WorkingSetSize', ctypes.c_size_t),
                    ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                    ('PagefileUsage', ctypes.c_size_t),
                    ('PeakPagefileUsage', ctypes.c_size_t)]

    class FT(ctypes.Structure):
        _fields_ = [('a', wintypes.DWORD), ('b', wintypes.DWORD)]

    pmc = PMC_REAL()
    pmc.cb = ctypes.sizeof(PMC_REAL)
    pmc.PageFaultCount = 7
    pmc.PeakWorkingSetSize = 300 * 1048576
    pmc.WorkingSetSize = 100 * 1048576
    cemns = 25 * 10_000_000  # 25 s de CPU em unidades de 100ns

    class K32Falso:
        @staticmethod
        def GetProcessMemoryInfo(handle, p_out, cb):
            assert cb == ctypes.sizeof(PMC_REAL)
            ctypes.memmove(p_out, ctypes.addressof(pmc), cb)
            return 1

        @staticmethod
        def GetProcessTimes(handle, c, e, k, u):
            for ft, val in ((k, cemns), (u, 0)):
                alvo = FT()
                alvo.a = val & 0xFFFFFFFF
                alvo.b = (val >> 32) & 0xFFFFFFFF
                ctypes.memmove(ft, ctypes.addressof(alvo), ctypes.sizeof(FT))
            return 1

    ram, cpu = roteiro._mem_cpu_windows(4321, 999, k32=K32Falso)
    assert ram == 300.0  # Peak, NAO o WorkingSetSize de 100
    assert cpu == 25.0


def _db(path, linhas):
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE IF NOT EXISTS order_intents'
                 ' (state TEXT, settle_profit TEXT)')
    conn.executemany('INSERT INTO order_intents VALUES (?, ?)', linhas)
    conn.commit()
    conn.close()


def _probe(work_root, n):
    with (Path(work_root) / 'token-probe.jsonl').open('a', encoding='utf-8') as fh:
        for _ in range(n):
            fh.write(json.dumps({'status': 'reconectado'}) + '\n')


def test_reconexoes_em_delta_2_para_3_da_1(tmp_path):
    db = tmp_path / 'db.sqlite'
    agora = 1_800_000_000
    ep = ((agora // 900) * 900) + 900
    from datetime import datetime, timezone
    iso = datetime.fromtimestamp(ep, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    def spawn(parte, fim):
        _db(db, [('settled', '1.00')])
        _probe(tmp_path, 2 if parte == 'A' else 3)  # contador cumulativo
        return 0

    # cumulativo real: A termina com 2, B com 2+3=5? Nao: contador unico
    # por work_root; o fake escreve 2 linhas na A e mais 3 na B => 5
    # acumuladas; o resumo da B TEM de marcar 3 (delta).
    ev = roteiro.roda_longa(janela_inicio=iso, spawn=spawn, agora=agora,
                            work_root=tmp_path, db_path=db, build='b' * 40,
                            exe_sha256='e' * 64)
    resumo = json.loads((tmp_path / 'resumo-longa.json').read_text())
    a, b = resumo['partes']
    assert a['metricas']['reconexoes'] == 2
    assert b['metricas']['reconexoes'] == 3
