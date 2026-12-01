"""update1 (decisão registrada, regra: nada desligado no instalador):
ODT_RECONCILIA_NO_BOOT=1 LIGADO por padrao no perfil do launcher -
restart com contrato aberto reconcilia da Deriv no boot em vez do
HALT intents_manual_review (episodio 14:51 BRT). A funcao
reconcilia_no_boot NAO muda: sem a env segue 'reconcilia_desligado'
(fail-closed) e o caminho reconciliavel exige classificacao
'reconciliavel' + rc 0 + status reconcile_only + audit limpo.
"""
import pathlib

import scripts.launcher_demo_continuo as launcher

RAIZ = pathlib.Path(__file__).resolve().parents[1]
SRC = (RAIZ / 'scripts' / 'launcher_demo_continuo.py').read_text(
    encoding='utf-8')
BLOCO = SRC[SRC.index('_PERFIL_ENV_FIXA = {'):]
BLOCO = BLOCO[:BLOCO.index('\n}\n')]


def test_flag_ligada_no_perfil():
    assert "'ODT_RECONCILIA_NO_BOOT': '1'" in BLOCO


def test_funcao_segue_fail_closed_sem_env():
    ok, motivo = launcher.reconcilia_no_boot(
        cfg=object(), agora=lambda: 0, spawn=None, status_final=None,
        audit_limpo=None, environ={})
    assert ok is False and motivo == 'reconcilia_desligado'


def test_pendencia_nao_reconciliavel_segue_halt():
    ok, motivo = launcher.reconcilia_no_boot(
        cfg=type('C', (), {'db_path': 'x'})(), agora=lambda: 0,
        spawn=None, status_final=None, audit_limpo=None,
        classifica=lambda db: 'bloqueado',
        environ={'ODT_RECONCILIA_NO_BOOT': '1'})
    assert ok is False and motivo == 'pendencia_nao_reconciliavel'
