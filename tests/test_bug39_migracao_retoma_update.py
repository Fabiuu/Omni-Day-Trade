# Issue 625: update por cima durante a migracao de evidencia
# retoma do checkpoint (tempo creditado, pasta do ensaio reusada)
# em vez de comecar outra janela cheia; gate nao afrouxa.
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.storage.continuo_status import read_continuo_status
from scripts.gerar_evidencia_dry_instalado import (
    JANELA_MIGRACAO_S, _grava_status, comando_controlador,
    janela_retomada_s, ler_checkpoint)

COMMIT = 'a' * 40
# Epoch alinhado a grade de 900s para contas deterministicas.
BASE = 900 * 2000000


def _checkpoint(tmp_path, *, inicio, status='rodando', out=True):
    work = tmp_path / 'work'
    out_dir = work / 'evidencia-dry-ensaio' / 'out'
    if out:
        out_dir.mkdir(parents=True, exist_ok=True)
    doc = {'status': status, 'rc': None, 'ts': int(inicio),
           'inicio_ts': int(inicio), 'modo': 'DEMO',
           'out_dir': 'evidencia-dry-ensaio/out'}
    (work / 'migracao-evidencia.json').write_text(
        json.dumps(doc), encoding='utf-8')
    return out_dir


def test_janela_retomada_credita_tempo_decorrido():
    # 20 min decorridos: so o restante ate a proxima borda com
    # folga (13 min), nunca outra janela cheia de 30 min.
    janela = janela_retomada_s(BASE, BASE + 1200)
    assert janela == 780
    assert janela < JANELA_MIGRACAO_S
    # Perto do fim, o minimo e a proxima borda com folga, para a
    # borda que fecha rodar no codigo novo.
    janela = janela_retomada_s(BASE, BASE + 1740)
    assert janela == 900 - 840 + 180
    # Borda abrindo em menos de 60s e pulada (coleta ja aberta).
    janela = janela_retomada_s(BASE, BASE + 1790)
    assert janela == 900 - 890 + 900 + 180


def test_checkpoint_valido_retoma_pasta_e_janela(tmp_path):
    out_dir = _checkpoint(tmp_path, inicio=BASE)
    cp = ler_checkpoint(tmp_path, agora=BASE + 1200)
    assert cp is not None
    assert cp['inicio_ts'] == BASE
    assert cp['out_dir'] == out_dir
    assert cp['janela_s'] == 780


def test_checkpoint_velho_encerrado_ou_ilegivel_nao_encurta(tmp_path):
    _checkpoint(tmp_path, inicio=BASE)
    assert ler_checkpoint(tmp_path, agora=BASE + 2701) is None
    _checkpoint(tmp_path, inicio=BASE, status='ok')
    assert ler_checkpoint(tmp_path, agora=BASE + 60) is None
    work = tmp_path / 'work'
    (work / 'migracao-evidencia.json').write_text(
        '{quebrado', encoding='utf-8')
    assert ler_checkpoint(tmp_path, agora=BASE + 60) is None
    # Pasta fora do padrao fechado nao e reusada.
    doc = {'status': 'rodando', 'ts': BASE, 'inicio_ts': BASE,
           'out_dir': '../fora/out'}
    (work / 'migracao-evidencia.json').write_text(
        json.dumps(doc), encoding='utf-8')
    cp = ler_checkpoint(tmp_path, agora=BASE + 1200)
    assert cp is not None and cp['out_dir'] is None


def test_comando_controlador_janela_restante(tmp_path):
    ps = comando_controlador(tmp_path, tmp_path / 'out', COMMIT,
                             janela_s=600)[-1]
    assert '-MaxMinutes 10' in ps
    assert '-DryDeadlineSeconds 900' in ps
    assert '-DeadlineSeconds 900' in ps
    assert '-MaxAttempts 1' in ps and '-MaxJanelasLimpas 1' in ps
    ps = comando_controlador(tmp_path, tmp_path / 'out', COMMIT)[-1]
    assert '-MaxMinutes 30' in ps
    assert '-DryDeadlineSeconds 2100' in ps


def test_status_retomada_preserva_inicio_e_prazo(tmp_path):
    (tmp_path / 'COMMIT').write_text(COMMIT, encoding='utf-8')
    _grava_status(tmp_path, 'rodando', None, inicio_ts=BASE,
                  prazo_ts=BASE + 2400, retomada=True,
                  out_dir='evidencia-dry-ensaio/out')
    doc = json.loads((tmp_path / 'work' / 'migracao-evidencia.json')
                     .read_text(encoding='utf-8'))
    assert doc['ts'] == BASE and doc['inicio_ts'] == BASE
    assert doc['prazo_ts'] == BASE + 2400
    assert doc['retomada'] is True
    assert doc['out_dir'] == 'evidencia-dry-ensaio/out'


def test_painel_retomada_nao_zera_idade_nem_falta(tmp_path):
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps({'symbol': 'frxEURJPY', 'ts_epoch': BASE,
                    'gate_reason': 'analise_continua_sem_quorum',
                    't_ciclo_s': 9.0,
                    'timing_etapas_s': {'coleta_s': 10.0}}) + '\n',
        encoding='utf-8')
    (tmp_path / 'migracao-evidencia.json').write_text(json.dumps(
        {'status': 'rodando', 'rc': None, 'ts': BASE,
         'inicio_ts': BASE, 'prazo_ts': BASE + 2400,
         'retomada': True}), encoding='utf-8')
    out = read_continuo_status(tmp_path, symbol='frxEURUSD',
                               now_epoch=BASE + 1900.0)
    mig = out['migracao_evidencia']
    assert mig['idade_s'] == 1900.0
    assert mig['teto_s'] == 2400.0
    assert mig['falta_s'] == 500.0
    assert mig['retomada'] is True
