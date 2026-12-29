"""Continuo refem de migracao orfa + idade so de linha com votos.

Campo DEMO: gerador de evidencia morto no meio (instalacao/rollback
por cima) nunca gravou falhou; o status 'rodando' ficou orfao alem
do teto, o painel forcava migracao_parada/live=false para sempre
mesmo com relay operando e decisoes frescas, e a idade do continuo
so renovava em linha COM votos -- linha analise_continua_sem_quorum
(sem votos) fresca nao renovava, entao sequencia sem quorum tambem
derrubava o live com o motor ciclando. O gerador ainda esperava o
controlador sem timeout proprio (so a bandeja matava, e so o filho
que ela mesma tinha lancado).
"""
import json
import sys

from engine.storage.continuo_status import read_continuo_status
from scripts import gerar_evidencia_dry_instalado as gerador

AGORA = 10000.0


def _work(tmp_path, *, migracao_ts, ciclo_fresco_ts):
    linhas = [
        {'symbol': 'frxEURUSD', 'ts_epoch': AGORA - 4606.0,
         'gate_reason': 'resumo_ciclo', 'quorum_dir': 1.0,
         'votes': {'favor': {'status': 'available',
                             'action': 'CALL', 'confidence': 0.7}}},
        {'symbol': 'frxEURUSD', 'ts_epoch': ciclo_fresco_ts,
         'gate_reason': 'analise_continua_sem_quorum'},
    ]
    (tmp_path / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas) + '\n',
        encoding='utf-8')
    (tmp_path / 'migracao-evidencia.json').write_text(
        json.dumps({'status': 'rodando', 'rc': None,
                    'ts': migracao_ts}), encoding='utf-8')
    return tmp_path


def test_migracao_orfa_expirada_nao_segura_continuo(tmp_path):
    # Idades do campo: votos 4606s, migracao rodando 2975s
    # (teto 1800s), ciclo sem_quorum fresco sem votos.
    work = _work(tmp_path, migracao_ts=AGORA - 2975.0,
                 ciclo_fresco_ts=AGORA - 100.0)
    out = read_continuo_status(work, now_epoch=AGORA)
    assert out['migracao_evidencia']['expirada'] is True
    assert out.get('estado_robo') not in (
        'migrando_evidencia', 'migracao_parada')
    assert out['live'] is True
    assert out['gate_reason'] == 'analise_continua_sem_quorum'


def test_migracao_dentro_do_teto_com_folga_ainda_bloqueia(tmp_path):
    # 2000s: acima do teto de 1800s mas dentro da folga do
    # deadline do controlador (janela+300s); segue migrando.
    work = _work(tmp_path, migracao_ts=AGORA - 2000.0,
                 ciclo_fresco_ts=AGORA - 100.0)
    out = read_continuo_status(work, now_epoch=AGORA)
    assert out['migracao_evidencia']['expirada'] is False
    assert out['estado_robo'] in (
        'migrando_evidencia', 'migracao_parada')
    assert out['live'] is False


def test_sem_ciclo_fresco_live_segue_false(tmp_path):
    # Migracao expirada nao inventa frescor: sem ciclo novo do
    # par alem de duas bordas, live continua false.
    work = _work(tmp_path, migracao_ts=AGORA - 2975.0,
                 ciclo_fresco_ts=AGORA - 4000.0)
    out = read_continuo_status(work, now_epoch=AGORA)
    assert out['migracao_evidencia']['expirada'] is True
    assert out['live'] is False


def test_gerador_timeout_mata_controlador_travado(tmp_path):
    log = tmp_path / 'controller.all.txt'
    with open(log, 'ab') as fo:
        rc = gerador._roda_controlador(
            [sys.executable, '-c', 'import time; time.sleep(30)'],
            stdout=fo, env=None, cwd=str(tmp_path), timeout_s=0.5)
    assert rc == gerador.RC_CONTROLADOR_TIMEOUT


def test_gerador_controlador_normal_rc_intacto(tmp_path):
    log = tmp_path / 'controller.all.txt'
    with open(log, 'ab') as fo:
        rc = gerador._roda_controlador(
            [sys.executable, '-c', 'raise SystemExit(7)'],
            stdout=fo, env=None, cwd=str(tmp_path), timeout_s=30)
    assert rc == 7
