"""Bug 11: destino padrao do backup fora do work e recusa com estado.

A tarefa agendada padrao apontava o destino para dentro do work e o
runner recusava antes de registrar qualquer estado: backup nunca rodava
e o painel mostrava sem_backup para sempre.
"""
from pathlib import Path

import pytest

import scripts.run_backup_daily as rbd
from engine.data import saude_fontes
from engine.ops import backup_status

R = Path(__file__).resolve().parents[1]


def test_destino_padrao_da_tarefa_fora_do_work():
    s = (R / 'ops/painel/omni-backup-task.ps1').read_text(encoding='utf-8')
    assert "Join-Path $work 'backup-drive'" not in s
    assert "Join-Path $InstallDir 'backup-drive'" in s


def test_recusa_destino_dentro_do_work_registra_estado(tmp_path):
    work = tmp_path / 'work'
    destino = work / 'backup-drive'
    destino.mkdir(parents=True)
    with pytest.raises(ValueError, match='dentro do work_root'):
        rbd.main(str(work), str(destino), ['x'], once=True,
                 work_root=str(work))
    estado = backup_status.ler(str(work))
    assert estado['estado'] == 'falhou'
    assert estado['erro_classe'] == 'DestinoDentroDoWork'
    assert estado['falhas_seguidas'] == 1
    assert estado['ultima_tentativa_ts'] is not None
    fonte = saude_fontes.avalia(str(work), ('backup',))['backup']
    assert fonte['estado'] == 'FALHA'
    assert fonte['erro'] == 'DestinoDentroDoWork'
