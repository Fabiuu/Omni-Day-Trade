"""update1 (decisão registrada via parent): painel local le o universo dos 25
pares do seletor (whitelist do continuo alargada; sem R_100/sintetico).

Causa PROVADA no PC (Driver 12:04): _SYMBOLS fixo em 3 pares fazia
/api/continuo/status devolver base 'unavailable' (200) para frxEURUSD
(sem linha desse par) e 422 invalid_symbol para frxAUDCAD (par operado
pelo seletor apos o patch do gate). A base vazia era aceita pelo
frontend estrito (v0.symbol===symbol) e ESCONDIA o relay, que tinha os
votos reais - cascata do "painel vazio" com motor operando.

Contrato preservado: par do universo sem linha propria segue
'unavailable' honesto (teste pinado antigo intacto); a marca
linha_simbolo=False marca a base unavailable; parcial bug 8: a rota
local responde 200 marcado (o 404 por desenho virava spam no
polling) e o painel descarta a base, caindo para o relay. Nenhum
voto de um par e atribuido a outro.
"""
import json
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.painel_estatico import add_painel_estatico
from engine.storage.continuo_status import (read_continuo_ciclos,
                                            read_continuo_status)


def _linha(symbol, **extra):
    linha = dict(cycle_id='c1', run_id='run-1', pid=1234, symbol=symbol,
                 direction='CALL', approved=False,
                 votes={'favor': dict(status='available', action='CALL',
                                      confidence=0.62,
                                      reason_code='trend')},
                 tokei=dict(block_new_entries=False, reason_code='ok'),
                 atlas=dict(adjustment=0.0, reason='ajuste_nao_aplicado'))
    linha.update(extra)
    return linha


def _work(tmp_path, linhas):
    (tmp_path / 'cycle-log.jsonl').write_text(
        ''.join(json.dumps(l) + '\n' for l in linhas), encoding='utf-8')
    return tmp_path


def test_universo25_aceita_par_operado_pelo_seletor(tmp_path):
    work = _work(tmp_path, [_linha('frxAUDCAD')])
    out = read_continuo_status(work, symbol='frxAUDCAD',
                               now_epoch=time.time())
    assert out['status'] == 'observed'
    assert out['symbol'] == 'frxAUDCAD'
    assert out['linha_simbolo'] is True
    votos = {a['id']: a for a in out['agents']}
    assert votos['favor']['status'] == 'observed'
    assert votos['favor']['direction'] == 'CALL'


def test_universo25_sem_linha_do_par_e_indisponivel_marcado(tmp_path):
    # Par do universo sem linha propria: 'unavailable' honesto MARCADO
    # (linha_simbolo=False) - nunca invalid_symbol para par do universo.
    work = _work(tmp_path, [_linha('frxAUDCAD')])
    out = read_continuo_status(work, symbol='frxUSDMXN',
                               now_epoch=time.time())
    assert out['status'] == 'unavailable'
    assert out['symbol'] == 'frxUSDMXN'
    assert out['linha_simbolo'] is False
    assert all(a['status'] == 'unavailable' for a in out['agents'])


def test_universo25_r100_e_sintetico_seguem_fail_closed(tmp_path):
    work = _work(tmp_path, [_linha('frxAUDCAD')])
    for simbolo in ('R_100', 'R_75', '1HZ100V', 'frxXXXXXX'):
        with pytest.raises(ValueError, match='invalid_symbol'):
            read_continuo_status(work, symbol=simbolo,
                                 now_epoch=time.time())


def test_universo25_ciclos_inclui_pares_do_seletor(tmp_path):
    work = _work(tmp_path, [_linha('frxAUDCAD'), _linha('frxEURUSD')])
    out = read_continuo_ciclos(work, limit=10)
    simbolos = {c['symbol'] for c in out['ciclos']}
    assert 'frxAUDCAD' in simbolos
    assert 'frxEURUSD' in simbolos


def test_universo25_sem_cycle_log_marca_ausente(tmp_path):
    out = read_continuo_status(tmp_path, symbol='frxGBPJPY',
                               now_epoch=time.time())
    assert out['status'] == 'unavailable'
    assert out['linha_simbolo'] is False


def test_rota_local_sem_linha_responde_200_marcado_sem_spam(tmp_path):
    # Parcial bug 8: sem linha do par, 200 com base unavailable marcada
    # (linha_simbolo=False); o frontend descarta e cai para o relay,
    # sem 404 repetido a cada polling.
    work = _work(tmp_path, [_linha('frxAUDCAD')])
    app = FastAPI()
    add_painel_estatico(app, static_dir=None, forex_root=str(work))
    cliente = TestClient(app)
    resp = cliente.get('/api/continuo/status?symbol=frxEURUSD')
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo['status'] == 'unavailable'
    assert corpo['linha_simbolo'] is False
    resp = cliente.get('/api/continuo/status?symbol=frxAUDCAD')
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo['status'] == 'observed'
    assert corpo['symbol'] == 'frxAUDCAD'
    assert corpo['linha_simbolo'] is True
    resp = cliente.get('/api/continuo/status?symbol=R_100')
    assert resp.status_code == 422
