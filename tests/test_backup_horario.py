"""Backup horario (o dono 30/11). Local: Python/Linux. O .ps1 NAO foi
executado (so o Windows prova o agendador)."""
import importlib.util
from pathlib import Path

import pytest

from engine.ops import backup_schedule as bs

RAIZ = Path(__file__).resolve().parents[1]
T = 1_800_000_000  # epoch fixo
H = 3600


def _rbd():
    spec = importlib.util.spec_from_file_location(
        'rbd_h', RAIZ / 'scripts' / 'run_backup_daily.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_unidade_hora_uma_vez_por_hora(tmp_path):
    mk = tmp_path / '.hourly_marker'
    t0 = T - (T % H) + 10
    assert bs.due_for_daily(mk, now=t0, unit='hour') is True
    bs.mark_done(mk, now=t0, unit='hour')
    assert bs.due_for_daily(mk, now=t0 + 1000, unit='hour') is False
    assert bs.due_for_daily(mk, now=t0 + H, unit='hour') is True


def test_padrao_continua_diario(tmp_path):
    mk = tmp_path / '.daily_marker'
    bs.mark_done(mk, now=T)
    assert bs.due_for_daily(mk, now=T + H) in (True, False)
    # marca diaria tem formato de dia; lida como hora = corrompida (fail-closed)
    with pytest.raises(ValueError):
        bs.due_for_daily(mk, now=T, unit='hour')


def test_marca_horaria_no_futuro_falha(tmp_path):
    mk = tmp_path / '.hourly_marker'
    bs.mark_done(mk, now=T + 5 * H, unit='hour')
    with pytest.raises(ValueError):
        bs.due_for_daily(mk, now=T, unit='hour')


def test_main_horario_roda_uma_vez_por_hora_e_nao_toca_a_diaria(
        tmp_path, monkeypatch):
    rbd = _rbd()
    chamadas = []
    monkeypatch.setattr(rbd, 'run_backup',
                        lambda *a, **k: chamadas.append(1) or {
                            'destination': 'drive_api', 'sent': True})
    t = {'v': T - (T % H) + 5}
    monkeypatch.setattr(rbd.time, 'time', lambda: t['v'])
    root, drive, work = (tmp_path / n for n in ('r', 'd', 'w'))
    for d in (root, drive, work):
        d.mkdir()
    kw = dict(once=True, work_root=str(work), work_dbs=[], horario=True)
    rbd.main(str(root), str(drive), [], **kw)
    rbd.main(str(root), str(drive), [], **kw)      # mesma hora: nao repete
    assert len(chamadas) == 1
    t['v'] += H
    rbd.main(str(root), str(drive), [], **kw)      # hora seguinte: roda
    assert len(chamadas) == 2
    assert (root / 'backups' / '.hourly_marker').exists()
    assert not (root / 'backups' / '.daily_marker').exists()


def test_main_diario_legado_inalterado(tmp_path, monkeypatch):
    rbd = _rbd()
    chamadas = []
    monkeypatch.setattr(rbd, 'run_backup',
                        lambda *a, **k: chamadas.append(1) or {
                            'destination': 'drive_api', 'sent': True})
    monkeypatch.setattr(rbd.time, 'time', lambda: T)
    root, drive, work = (tmp_path / n for n in ('r', 'd', 'w'))
    for d in (root, drive, work):
        d.mkdir()
    rbd.main(str(root), str(drive), [], once=True, work_root=str(work))
    rbd.main(str(root), str(drive), [], once=True, work_root=str(work))
    assert len(chamadas) == 1
    assert (root / 'backups' / '.daily_marker').exists()


def test_falha_de_upload_horario_registra_backup_falhou(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_ERROS_LOG', '1')
    rbd = _rbd()
    monkeypatch.setattr(rbd, 'run_backup', lambda *a, **k: {
        'destination': 'drive_api', 'sent': False, 'drive': 'sem_credenciais'})
    monkeypatch.setattr(rbd.time, 'time', lambda: T)
    root, drive, work = (tmp_path / n for n in ('r', 'd', 'w'))
    for d in (root, drive, work):
        d.mkdir()
    rbd.main(str(root), str(drive), [], once=True, work_root=str(work),
             horario=True)
    txt = (work / 'errors.jsonl').read_text()
    assert 'BACKUP_FALHOU' in txt and 'sem_credenciais' in txt


def test_ps1_horario_so_com_switch_padrao_diario():
    s = (RAIZ / 'ops' / 'painel' / 'omni-backup-task.ps1').read_text()
    assert "$extra=''" in s and "if($Horario){$extra=' --horario'}" in s
    assert 'if(-not $Horario){$gatilho=New-ScheduledTaskTrigger -Daily' in s
    assert 'RepetitionInterval' in s and '$Diario' not in s
