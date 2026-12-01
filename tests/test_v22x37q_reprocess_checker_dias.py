"""v22x37q: reprocess_memorias_settlement e o checker leem legado e o
layout particionado ops/_dias/<dia>/<conta>/."""
import shutil
from pathlib import Path

import pytest

import scripts.reprocess_memorias_settlement as rep
from engine.storage.forex_operation_store import OperationStore
from engine.storage.forex_operation_json import load_operation
from scripts.check_ensaio1_live_demo import verifica_post

import test_reprocess_memorias_settlement as base
import test_ensaio1_checker as chk


def _move_para_dias(work, dia='20261126'):
    """Move ops/DEMO/*.json do legado para ops/_dias/<dia>/DEMO/."""
    origem = work / 'ops' / 'DEMO'
    destino = work / 'ops' / '_dias' / dia / 'DEMO'
    destino.mkdir(parents=True)
    for arq in origem.glob('*.json'):
        shutil.move(str(arq), str(destino / arq.name))
    origem.rmdir()


def test_reprocess_le_espelho_no_layout_particionado(tmp_path):
    work = base._work_root(tmp_path, base.CID_A)
    _move_para_dias(work)
    assert not (work / 'ops' / 'DEMO').exists()
    out = rep.reprocessa_cid(base.ROOT, work, base.CID_A, log=lambda *a: None)
    assert out['depois'] == ['Kobe', 'analyst_news', 'env_guard']


def test_reprocess_sem_espelho_em_nenhum_layout_continua_fail_closed(tmp_path):
    work = base._work_root(tmp_path, base.CID_A, com_op=False)
    (work / 'ops' / '_dias' / '20261126' / 'DEMO').mkdir(parents=True)
    with pytest.raises(SystemExit):
        rep.reprocessa_cid(base.ROOT, work, base.CID_A, log=lambda *a: None)


def test_checker_acha_espelho_no_layout_particionado(tmp_path):
    work, db, out = chk._fixture_subida(tmp_path)
    s0, m0 = verifica_post(work, db, out)
    assert 'espelho_ops_ausente' not in m0
    _move_para_dias(work)
    s1, m1 = verifica_post(work, db, out)
    assert 'espelho_ops_ausente' not in m1
    assert (s1, m1) == (s0, m0)


def test_checker_continua_reprovando_sem_espelho(tmp_path):
    work, db, out = chk._fixture_subida(tmp_path, espelho=False)
    (work / 'ops' / '_dias' / '20261126' / 'DEMO').mkdir(parents=True)
    status, motivos = verifica_post(work, db, out)
    assert status == 'failed' and 'espelho_ops_ausente' in motivos
