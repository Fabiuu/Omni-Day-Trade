"""Intencao do backup com PID + inicio do processo: dono morto nao trava."""
import json
import os
import subprocess
import sys
import time

import pytest

import scripts.run_backup_daily as rbd
import engine.ops.backup_schedule as bs
from engine.ops.backup_schedule import (attempt_path, attempt_state,
                                        proc_token, record_attempt,
                                        resolve_attempt)

def _escreve(marker, dados):
    a = attempt_path(marker)
    a.parent.mkdir(parents=True, exist_ok=True)
    a.write_text(dados if isinstance(dados, str) else json.dumps(dados))


def _morto():
    p = subprocess.Popen([sys.executable, '-c', 'pass'])
    p.wait()
    return p.pid


def test_token_vivo_do_pytest_estavel_e_filho_encerrado_none():
    # roda nos dois SOs: Linux usa /proc, Windows usa OpenProcess/GetProcessTimes
    t1, t2 = proc_token(os.getpid()), proc_token(os.getpid())
    assert t1 and t1 == t2
    filho = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
    try:
        vivo = proc_token(filho.pid)
        assert vivo is not None
    finally:
        filho.kill()
        filho.wait()
    assert proc_token(filho.pid) is None


def test_token_do_proprio_processo_e_de_inexistente(tmp_path):
    assert proc_token(os.getpid())
    assert proc_token(_morto()) is None
    assert proc_token(0) is None and proc_token(-3) is None


def test_dono_vivo_recusa(tmp_path):
    m = tmp_path / 'backups' / '.daily_marker'
    record_attempt(m, now=1000)
    assert attempt_state(m) == 'alive'
    assert resolve_attempt(m, now=1001) == 'alive'
    assert attempt_path(m).exists()


def test_dono_morto_marca_interrompido_preserva_e_registra_evento(tmp_path):
    m = tmp_path / 'backups' / '.daily_marker'
    _escreve(m, {'v': 2, 'pid': _morto(), 'ts': 5, 'proc': '123'})
    assert resolve_attempt(m, now=2000) == 'interrupted'
    assert not attempt_path(m).exists()
    guardado = list(m.parent.glob('.daily_marker.attempt.interrompido-*'))
    assert len(guardado) == 1 and '"pid"' in guardado[0].read_text()
    ev = [json.loads(x) for x in (m.parent / '.daily_marker.eventos.jsonl').read_text().splitlines()]
    assert ev[0]['evento'] == 'BACKUP_INTERROMPIDO' and ev[0]['ts'] == 2000


def test_pid_reaproveitado_por_outro_processo_conta_como_morto(tmp_path):
    m = tmp_path / 'backups' / '.daily_marker'
    # reinicio da maquina: o PID gravado existe de novo, mas com outro inicio
    _escreve(m, {'v': 2, 'pid': os.getpid(), 'ts': 5, 'proc': 'inicio_de_antes_do_reboot'})
    assert attempt_state(m) == 'dead'
    assert resolve_attempt(m, now=3000) == 'interrupted'


def test_ilegivel_vazio_e_formato_antigo_sao_interrompidos(tmp_path):
    for i, conteudo in enumerate(['', '{"v":1}', 'lixo{', '{"pid":"x"}']):
        m = tmp_path / ('b%d' % i) / '.daily_marker'
        _escreve(m, conteudo)
        assert resolve_attempt(m, now=10 + i) == 'interrupted'


def test_sem_intencao_devolve_none(tmp_path):
    assert resolve_attempt(tmp_path / 'x' / '.daily_marker', now=1) == 'none'


def _main(tmp_path, monkeypatch, fake):
    monkeypatch.setattr(rbd, 'run_backup', fake)
    monkeypatch.setattr(rbd, 'prune_old_backups', lambda *a, **k: {'deleted': [], 'apagaria': []})
    (tmp_path / 'root').mkdir(exist_ok=True)
    rbd.main(str(tmp_path / 'root'), str(tmp_path / 'drive'), ['x'], once=True)
    return tmp_path / 'root' / 'backups' / '.daily_marker'


def test_reinicio_no_meio_do_backup_o_diario_seguinte_roda(tmp_path, monkeypatch):
    m = tmp_path / 'root' / 'backups' / '.daily_marker'
    _escreve(m, {'v': 2, 'pid': _morto(), 'ts': 5, 'proc': '1'})
    chamado = []
    marker = _main(tmp_path, monkeypatch, lambda *a, **k: chamado.append(1))
    assert chamado == [1]
    assert not attempt_path(marker).exists()
    assert list(marker.parent.glob('.daily_marker.attempt.interrompido-*'))
    assert marker.exists()


def test_dono_vivo_no_main_nao_roda_o_backup(tmp_path, monkeypatch):
    m = tmp_path / 'root' / 'backups' / '.daily_marker'
    record_attempt(m)
    chamado = []
    with pytest.raises(RuntimeError, match='owner_alive'):
        _main(tmp_path, monkeypatch, lambda *a, **k: chamado.append(1))
    assert chamado == [] and attempt_path(m).exists()
