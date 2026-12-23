"""v22x11 (Driver 06:47, opcao B): leitor read-only dos registros
REAIS do runner continuo (cycle-log.jsonl + decisions) para o painel.

Contrato: nada de votos sintetizados (agente sem registro na linha =
'unavailable'); shadow/hipotetico nunca vira BUY; leitura quebrada =
indisponivel honesto. O runner continuo NAO grava forex_directional_*
no journal (Orchestrator com conn=None).
"""
import json
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from engine.storage.continuo_status import (read_continuo_ciclos,
                                            read_continuo_decisoes,
                                            read_continuo_status)
from engine.api.painel_readonly import create_app


def _linha(symbol='frxEURUSD', votes=None, ts='2026-11-23T09:45:00+00:00',
           **extra):
    # Driver gate v22x11 item 2: a linha REAL do cycle-log NAO tem ts
    # (so run_id/pid de _cycle_line_identity); ts=None reproduz isso.
    if ts is None:
        linha = dict(cycle_id='c1', run_id='run-1', pid=1234,
                     symbol=symbol, direction='CALL', approved=False,
                     gate_reason='reservation_refused')
        linha.update(extra)
        if votes is not False:
            linha['votes'] = (votes if votes is not None else {
                'favor': dict(status='available', action='CALL',
                              confidence=0.62, reason_code='trend'),
            })
            linha.setdefault('tokei', dict(block_new_entries=False,
                                           reason_code='ok'))
            linha.setdefault('atlas', dict(adjustment=0.0,
                                           reason='ajuste_nao_aplicado'))
        return linha
    linha = dict(cycle_id='c1', ts=ts, run_id='run-1', pid=1234,
                 symbol=symbol, direction='CALL', approved=False,
                 gate_reason='reservation_refused',
                 votes=(votes if votes is not None else {
                     'favor': dict(status='available', action='CALL',
                                   confidence=0.62, reason_code='trend'),
                     'contra': dict(status='abstain', action=None,
                                    confidence=None, reason_code='sem_contexto'),
                 }),
                 tokei=dict(block_new_entries=False, reason_code='ok'),
                 atlas=dict(adjustment=0.0, reason='ajuste_nao_aplicado'))
    linha.update(extra)
    return linha


def _work(tmp_path, linhas):
    (tmp_path / 'cycle-log.jsonl').write_text(
        ''.join(json.dumps(l) + '\n' for l in linhas), encoding='utf-8')
    return tmp_path


def test_status_ultimo_ciclo_real_com_votos_reais(tmp_path):
    work = _work(tmp_path, [_linha()])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['source'] == 'cycle_log' and out['status'] == 'observed'
    assert out['conta'] == 'DEMO' and out['run_id'] == 'run-1'
    assert out['execution_allowed'] is False
    assert out['real_activation_available'] is False
    agentes = {a['id']: a for a in out['agents']}
    assert agentes['favor']['status'] == 'observed'
    assert agentes['favor']['direction'] == 'CALL'
    assert agentes['favor']['confidence'] == 0.62
    # abstencao REAL: nao vira voto (sem sintese)
    assert agentes['contra']['status'] == 'unavailable'
    assert agentes['contra']['direction'] is None
    assert agentes['contra']['reason_code'] == 'sem_contexto'
    # agente sem registro na linha: unavailable honesto
    assert agentes['synthesis']['status'] == 'unavailable'
    assert out['tokei']['status'] == 'observed'
    assert out['tokei']['block_new_entries'] is False
    assert out['atlas']['status'] == 'observed'
    assert out['atlas']['adjustment'] == 0.0


def test_status_sem_linha_do_simbolo_e_indisponivel_honesto(tmp_path):
    work = _work(tmp_path, [_linha(symbol='frxGBPUSD')])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'unavailable'
    assert all(a['status'] == 'unavailable' for a in out['agents'])


def test_status_sem_cycle_log_e_indisponivel_honesto(tmp_path):
    out = read_continuo_status(tmp_path, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'unavailable' and out['age_s'] is None


def test_status_ignora_linha_corrompida_e_usa_a_valida(tmp_path):
    p = tmp_path / 'cycle-log.jsonl'
    p.write_text('{lixo\n' + json.dumps(_linha()) + '\n', encoding='utf-8')
    out = read_continuo_status(tmp_path, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'observed'


def test_status_linha_futura_nao_vale(tmp_path):
    work = _work(tmp_path, [_linha(ts='2999-01-01T00:00:00+00:00')])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'unavailable'


def test_status_sem_ts_usa_mtime_marcado(tmp_path):
    """Driver gate item 2: linha real sem ts -> idade pelo mtime do
    arquivo, MARCADO (age_fonte='mtime_arquivo'); nada de ts inventado."""
    work = _work(tmp_path, [_linha(ts=None)])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'observed'
    assert out['age_fonte'] == 'mtime_arquivo'
    assert out['age_s'] is not None and out['age_s'] >= 0


def test_status_linha_com_ts_marca_ts_linha(tmp_path):
    work = _work(tmp_path, [_linha()])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'observed' and out['age_fonte'] == 'ts_linha'


def _export(tmp_path, linhas, dia='2026-11-23'):
    (tmp_path / ('votes-%s.jsonl' % dia)).write_text(
        ''.join(json.dumps(l) + '\n' for l in linhas), encoding='utf-8')


def test_borda_recusada_usa_votos_reais_do_export(tmp_path):
    """Driver gate item 1: reservation_refused sai SEM votes no
    cycle-log; os votos REAIS da MESMA borda (cycle_id) vem do
    export --export-votes-jsonl (direction, nao action)."""
    work = _work(tmp_path, [_linha(ts=None, votes=False,
                                   gate_reason='reservation_refused')])
    _export(tmp_path, [dict(
        cycle_id='c1', ts='2026-11-23T09:45:00+00:00',
        votes={'favor': dict(status='available', direction='PUT',
                             confidence=0.71, reason_code='trend')},
        controles={'entry_timer': dict(block_new_entries=True,
                                       reason_code='high_impact_news'),
                   'analyst_context_score': dict(adjustment=-0.02)})])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'observed'
    assert out['gate_reason'] == 'reservation_refused'
    agentes = {a['id']: a for a in out['agents']}
    assert agentes['favor']['status'] == 'observed'
    assert agentes['favor']['direction'] == 'PUT'
    assert agentes['favor']['confidence'] == 0.71
    assert out['tokei']['block_new_entries'] is True
    assert out['atlas']['adjustment'] == -0.02
    # ts do export (a idade e da MESMA borda, marcada ts_linha)
    assert out['age_fonte'] == 'ts_linha'


def test_linha_refused_sem_cycle_id_vincula_anterior_mesmo_run(tmp_path):
    """Driver gate v22x14 (replay da evidencia real 06:45): a linha
    reservation_refused NAO tem cycle_id; a linha anterior do MESMO
    symbol e MESMO run_id (collect_window da mesma borda) tem, e o
    votes-export correspondente existe. Vincula retroativamente e
    preserva o gate final refused."""
    coleta = _linha(ts=None, votes=False, gate_reason='collect_window')
    coleta['cycle_id'] = 'borda-0645'
    refused = _linha(ts=None, votes=False,
                     gate_reason='reservation_refused')
    refused.pop('cycle_id')
    work = _work(tmp_path, [coleta, refused])
    _export(tmp_path, [dict(
        cycle_id='borda-0645', ts='2026-11-23T09:45:00+00:00',
        votes={'favor': dict(status='available', direction='CALL',
                             confidence=0.66, reason_code='trend'),
               'contra': dict(status='abstain', direction=None,
                              confidence=None, reason_code='candle')})])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'observed'
    assert out['gate_reason'] == 'reservation_refused'
    agentes = {a['id']: a for a in out['agents']}
    assert agentes['favor']['direction'] == 'CALL'
    assert agentes['favor']['confidence'] == 0.66
    assert agentes['contra']['status'] == 'unavailable'


def test_linha_refused_nao_cruza_run_nem_par(tmp_path):
    """A vinculacao retroativa NUNCA cruza run_id nem symbol."""
    coleta_outro_run = _linha(ts=None, votes=False,
                              gate_reason='collect_window')
    coleta_outro_run['cycle_id'] = 'borda-x'
    coleta_outro_run['run_id'] = 'run-ANTIGO'
    refused = _linha(ts=None, votes=False,
                     gate_reason='reservation_refused')
    refused.pop('cycle_id')
    work = _work(tmp_path, [coleta_outro_run, refused])
    _export(tmp_path, [dict(
        cycle_id='borda-x', ts='2026-11-23T09:45:00+00:00',
        votes={'favor': dict(status='available', direction='CALL',
                             confidence=0.9)})])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'unavailable'


def test_export_de_outro_ciclo_nao_vaza_para_a_borda(tmp_path):
    """Sem cycle_id casando, o export NAO e usado (a linha do export
    nao carrega symbol - juntar pelo arquivo inteiro mostraria voto
    de OUTRO par). Indisponivel honesto."""
    work = _work(tmp_path, [_linha(ts=None, votes=False,
                                   gate_reason='collect_window')])
    _export(tmp_path, [dict(
        cycle_id='OUTRO', ts='2026-11-23T09:45:00+00:00',
        votes={'favor': dict(status='available', direction='CALL',
                             confidence=0.9)})])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'unavailable'
    assert all(a['status'] == 'unavailable' for a in out['agents'])


def test_ciclos_resumo_e_decisoes_reais(tmp_path):
    work = _work(tmp_path, [
        _linha(gate_reason='reservation_refused'),
        _linha(cycle_id='c2', approved=True, result='settled',
               payout_abaixo_piso='sim'),
    ])
    out = read_continuo_ciclos(work, limit=10)
    assert [c['cycle_id'] for c in out['ciclos']] == ['c2', 'c1']
    assert out['ciclos'][0]['payout_abaixo_piso'] == 'sim'
    assert out['ciclos'][1]['gate_reason'] == 'reservation_refused'

    db = tmp_path / 'run.sqlite'
    conn = sqlite3.connect(str(db))
    conn.execute('CREATE TABLE signals (id INTEGER PRIMARY KEY'
                 ' AUTOINCREMENT)')
    conn.execute('CREATE TABLE decisions ('
                 ' id INTEGER PRIMARY KEY AUTOINCREMENT,'
                 ' signal_id INTEGER NOT NULL, direction TEXT NOT NULL,'
                 ' payout REAL NOT NULL, duration_s INTEGER NOT NULL,'
                 ' approved INTEGER NOT NULL, stake REAL NOT NULL,'
                 ' reasons TEXT NOT NULL, conta TEXT NOT NULL)')
    conn.execute("INSERT INTO decisions VALUES (1, 1, 'CALL', 1.77, 900,"
                 " 0, 1.0, '[\"abortada=reservation_refused\"]', 'DEMO')")
    conn.commit()
    conn.close()
    dec = read_continuo_decisoes(db, limit=10)
    assert dec['decisoes'][0]['approved'] is False
    assert dec['decisoes'][0]['reasons'] == ['abortada=reservation_refused']
    assert dec['decisoes'][0]['conta'] == 'DEMO'


def test_decisoes_db_ausente_falha_fechado(tmp_path):
    with pytest.raises(ValueError):
        read_continuo_decisoes(tmp_path / 'nao.sqlite', limit=10)


def test_rotas_no_app_do_painel(tmp_path, monkeypatch):
    _work(tmp_path, [_linha()])
    db = tmp_path / 'run.sqlite'
    sqlite3.connect(str(db)).execute(
        'CREATE TABLE decisions (id INTEGER PRIMARY KEY AUTOINCREMENT,'
        ' signal_id INTEGER NOT NULL, direction TEXT NOT NULL,'
        ' payout REAL NOT NULL, duration_s INTEGER NOT NULL,'
        ' approved INTEGER NOT NULL, stake REAL NOT NULL,'
        ' reasons TEXT NOT NULL, conta TEXT NOT NULL)').connection.close()
    app = create_app(database_path=str(db), host_root=str(tmp_path))
    cli = TestClient(app)
    r = cli.get('/continuo/status?symbol=frxEURUSD')
    assert r.status_code == 200
    corpo = r.json()
    assert corpo['source'] == 'cycle_log' and corpo['status'] == 'observed'
    assert cli.get('/continuo/status?symbol=frxDOGE').status_code == 422
    assert cli.get('/continuo/ciclos').status_code == 200
    assert cli.get('/continuo/decisoes').status_code == 200
    # nada de escrita: rota POST nao existe
    assert cli.post('/continuo/status').status_code in (404, 405)


def test_replay_evidencia_real_continuo_0645(tmp_path):
    """Replay VERBATIM do cycle-log real das 06:45 (evidencia do Driver,
    /downloads b8cf485-continuous0645): primeiro_candle -> collect_window
    (com cycle_id, SEM votes) -> reservation_refused (SEM cycle_id, SEM
    votes, gate_erro PAYOUT_BELOW_MIN). O leitor vincula o cycle_id da
    linha de coleta (mesmo symbol/run_id), casa o votes-export e mostra
    os votos REAIS preservando o gate refused."""
    linhas = [
        {"pid": 8372, "result": "primeiro_candle",
         "run_id": "ep-1795427100-a1-l16236"},
        {"approved": False, "candle_close_antes": 1795427040,
         "candle_close_depois": 1795427040, "candle_anchor_offset_ms": 8033,
         "coleta_span_s": 8.638,
         "cycle_id": "frxEURUSD:1795427040:1795427100",
         "gate_reason": "collect_window", "pid": 8372,
         "run_id": "ep-1795427100-a1-l16236", "symbol": "frxEURUSD"},
        {"approved": True, "direction": "CALL", "gate_erro": "Stop",
         "gate_erro_codigo": "PAYOUT_BELOW_MIN",
         "gate_reason": "reservation_refused", "pid": 8372,
         "run_id": "ep-1795427100-a1-l16236", "symbol": "frxEURUSD"},
    ]
    work = _work(tmp_path, linhas)
    _export(tmp_path, [dict(
        cycle_id='frxEURUSD:1795427040:1795427100',
        ts='2026-11-23T09:45:10+00:00',
        votes={'favor': dict(status='available', direction='CALL',
                             confidence=0.7, reason_code='trend'),
               'contra': dict(status='available', direction='PUT',
                              confidence=0.4, reason_code='stretched')},
        controles={'entry_timer': dict(block_new_entries=False,
                                       reason_code='clear')})])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=time.time())
    assert out['status'] == 'observed'
    assert out['gate_reason'] == 'reservation_refused'
    assert out['run_id'] == 'ep-1795427100-a1-l16236'
    agentes = {a['id']: a for a in out['agents']}
    assert agentes['favor']['direction'] == 'CALL'
    assert agentes['contra']['direction'] == 'PUT'
    assert out['tokei']['block_new_entries'] is False
    assert out['age_fonte'] == 'ts_linha'


def test_live_exige_linha_fresca_e_sem_migracao(tmp_path):
    # Item 8: live nao e constante; linha atual sem bloqueio e viva,
    # linha velha ou migracao em curso nao fingem producao.
    agora = 1_800_000_000.0
    linha = _linha(ts=None, ts_epoch=agora - 60)
    work = _work(tmp_path, [linha])
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=agora)
    assert out['live'] is True and out['age_s'] == 60

    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=agora + 1801)
    assert out['live'] is False and out['status'] == 'observed'

    (tmp_path / 'migracao-evidencia.json').write_text(
        json.dumps({'status': 'rodando', 'rc': None, 'ts': agora}),
        encoding='utf-8')
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=agora)
    assert out['live'] is False
    assert out['estado_robo'] == 'migrando_evidencia'
