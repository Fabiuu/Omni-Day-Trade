"""Bug 29: borda-40, onda dos 25, dispatch alinhado, meta <=40s.

Campo DEMO (main 5bff028): episodio da borda 103,4s - ranking serial
~14s, pre-coleta 4,6s, onda unica 40,3s (concorrencia 6, 12 de 25
coletados, 13 vote_collection_failed), consumo serial ~8s e espera
do dispatch ate a grade ~36s, candle idade 82,5s no dispatch.
Correcao: janela E-40, candle alvo E-70, ranking paralelo, pre-coleta
dos 25, onda concorrencia 6 provada, deadline de coleta ancorado no inicio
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
    assert runner.DEADLINE_CICLO_S == 35.0
    assert runner.DEADLINE_COLETA_BORDA_S == 28.0
    assert runner.RESERVA_CONSUMO_DISPATCH_S == 7.0
    assert (runner.DEADLINE_COLETA_BORDA_S
            + runner.RESERVA_CONSUMO_DISPATCH_S) == 35.0


def test_onda25_concorrencia_e_rate():
    assert CONCORRENCIA_COLETA_BORDA == 8
    assert CONCORRENCIA_VOTACAO_BORDA == 6
    assert RATE_ARRANQUE_COLETA_S == 0.15
    assert RATE_ARRANQUE_VOTACAO_S == 0.1


def test_dispatch_alinhado_na_grade_sem_entry_imediato():
    assert '_entry_imediato_s' not in SRC
    assert 'entry_borda_s=entry_s' in SRC


def test_janela_e_deadline_ancorado_no_episodio():
    assert "JANELA_BORDA_S if _borda40_ativo" in SRC
    assert "90 if _borda40_ativo" in SRC
    assert "ciclo_t0 + DEADLINE_COLETA_BORDA_S" in SRC
    # ranking paralelo dos 25, ordem preservada pelo map
    assert "ThreadPoolExecutor" in SRC
    assert "_pool.map(" in SRC


def test_dispatch_alinhado_fases_na_grade():
    assert "ao_concluir=_salva_voto_onda" in SRC
    assert "em_fases=dict(" in SRC
    assert "utc=utc, sleep=sleep, entry_s=entry_s" in SRC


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


def test_onda_salva_conforme_chega_antes_do_corte():
    import asyncio

    from engine.application.ciclo_deadline import onda_unica
    salvos = []

    async def fn(i):
        await asyncio.sleep(0.01 if i < 2 else 5)
        return i

    async def salva(item, status, valor):
        salvos.append((item, status))

    out = asyncio.run(onda_unica(
        list(range(5)), fn, concorrencia=2, timeout_s=0.2,
        ao_concluir=salva))
    # Quem fechou foi salvo conforme chegou, antes do corte;
    # pendentes viram timeout sem descartar os salvos.
    assert salvos[:2] == [(0, 'ok'), (1, 'ok')]
    assert out[0] == ('ok', 0) and out[1] == ('ok', 1)
    assert all(out[i][0] == 'timeout' for i in (2, 3, 4))


def test_fases_escalam_para_restante_da_onda():
    # Item 8: depois de ranking/pre-coleta restam ~21s dos 28s de
    # coleta; as tres fases precisam caber juntas nesse restante.
    orcamento = runner._orcamento_fases_borda(21.0)
    assert abs(sum(orcamento.values()) - 21.0) < 1e-9
    assert orcamento['especialistas'] > orcamento['sintese']
    assert orcamento['sintese'] == orcamento['favor_contra']
    assert runner._orcamento_fases_borda(60.0) == {
        nome: float(valor)
        for nome, valor in runner.ORCAMENTO_FASES_VOTACAO_S.items()}
    assert '_deadline_fases_mono' in SRC
    assert 'phase_budget_s=_orcamento_fases' in SRC


def test_sonda_dedicada_nao_espera_aquecimento_inicial():
    # Item 8: sessao propria comeca a sondar ja; a espera legada so
    # protege a sessao principal quando nao ha fabrica dedicada.
    assert 'espera_inicial_s=(0.0 if _sonda_fab is not None' in SRC
    assert 'else 120.0)' in SRC
