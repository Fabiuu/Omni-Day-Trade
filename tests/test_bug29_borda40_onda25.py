"""Bug 29: borda-40, onda dos 25, dispatch imediato, meta <=40s.

Campo DEMO (main 5bff028): episodio da borda 103,4s - ranking serial
~14s, pre-coleta 4,6s, onda unica 40,3s (concorrencia 6, 12 de 25
coletados, 13 vote_collection_failed), consumo serial ~8s e espera
do dispatch ate a grade ~36s, candle idade 82,5s no dispatch.
Correcao: janela E-40, candle alvo E-70, ranking paralelo, pre-coleta
dos 25, onda concorrencia 13, deadline de coleta ancorado no inicio
do episodio (T+28s, reserva 12s consumo+dispatch), dispatch imediato
(entry decisao+3s, sem esperar a grade) e painel publicando tempos
do ultimo ciclo real mesmo sem linha do par pedido.
"""
import json
import pathlib

import scripts.aceite_1_live_demo as runner
from engine.application.coleta_paralela_borda import (
    CONCORRENCIA_COLETA_BORDA, CONCORRENCIA_VOTACAO_BORDA,
    RATE_ARRANQUE_COLETA_S, RATE_ARRANQUE_VOTACAO_S)
from engine.storage.continuo_status import read_continuo_status

SRC = pathlib.Path(runner.__file__).read_text(encoding='utf-8')


def test_orcamento_borda40_fecha_40():
    assert runner.DEADLINE_CICLO_S == 40.0
    assert runner.DEADLINE_COLETA_BORDA_S == 28.0
    assert runner.RESERVA_CONSUMO_DISPATCH_S == 12.0
    assert (runner.DEADLINE_COLETA_BORDA_S
            + runner.RESERVA_CONSUMO_DISPATCH_S) == 40.0


def test_onda25_concorrencia_e_rate():
    assert CONCORRENCIA_COLETA_BORDA == 25
    assert CONCORRENCIA_VOTACAO_BORDA == 13
    assert RATE_ARRANQUE_COLETA_S == 0.0
    assert RATE_ARRANQUE_VOTACAO_S == 0.1


def test_entry_imediato_lead_curto():
    assert runner._entry_imediato_s(1000.9) == 1003
    assert runner._entry_imediato_s(1000.0) == 1003


def test_janela_e_deadline_ancorado_no_episodio():
    assert "_janela_entrada = (40 if" in SRC
    assert "_candle_alvo_s = (70 if" in SRC
    assert "deadline_mono=ciclo_t0" in SRC
    assert "ciclo_t0 + DEADLINE_COLETA_BORDA_S" in SRC
    # ranking paralelo dos 25, ordem preservada pelo map
    assert "ThreadPoolExecutor" in SRC
    assert "_pool.map(" in SRC


def test_dispatch_imediato_sem_esperar_grade():
    assert "entry_borda_s=_entry_imediato_s(utc_borda())" in SRC
    assert "_entry_imediato = _entry_imediato_s(utc_borda())" in SRC
    assert "entry_s=_entry_imediato" in SRC


def test_painel_tempos_ultimo_ciclo_sem_linha_do_par(tmp_path):
    linhas = [
        {'symbol': 'frxAUDJPY', 'ts_epoch': 1000.0,
         'gate_reason': 'collect_window', 't_ciclo_s': 31.5,
         'timing_etapas_s': {'coleta_s': 15.0, 'ciclo_total_s': 31.5},
         'deadline_estourado': False},
        {'symbol': 'frxGBPUSD', 'ts_epoch': 1010.0,
         'gate_reason': 'analise_continua_sem_quorum',
         't_ciclo_s': 4.0},
    ]
    (tmp_path / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas) + '\n',
        encoding='utf-8')
    out = read_continuo_status(
        tmp_path, symbol='frxEURUSD', now_epoch=1020.0)
    assert out['linha_simbolo'] is False
    assert out['ultimo_simbolo'] == 'frxGBPUSD'
    assert out['ultimo_t_ciclo_s'] == 4.0
    assert out['timing_etapas_s']['coleta_s'] == 15.0
    assert out['ultimo_timing_simbolo'] == 'frxAUDJPY'
    assert out['deadline_estourado'] is False
