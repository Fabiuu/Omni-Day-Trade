"""Painel local: grafico do par exibido, placar dia/total e payout.

Sintomas de campo: grafico em preparacao com o par dos agentes
diferente do par default, Placar dia/Total acerto/Payout em
'sem dado' apesar de trades no dia. Causas: candles publicados so
para cfg.symbols, rota local de candles cortando wins/losses do
stats_dia e status continuo local sem ultimo_buy.
"""
import json
import sqlite3
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.painel_estatico import add_painel_estatico


def _db_candles(tmp_path):
    db = tmp_path / 'db.sqlite'
    conn = sqlite3.connect(str(db))
    conn.executescript(
        "CREATE TABLE candles(symbol TEXT, granularity_s INTEGER,"
        " epoch INTEGER, open REAL, high REAL, low REAL, close REAL);"
        "CREATE TABLE order_intents(state TEXT, settle_profit TEXT,"
        " settle_epoch INTEGER);")
    base = 1795000000
    for symbol in ('frxEURUSD', 'frxAUDCAD'):
        for e in (base, base + 900):
            conn.execute(
                "INSERT INTO candles VALUES (?,900,?,1.1,1.2,1.0,1.15)",
                (symbol, e))
    conn.commit()
    conn.close()
    return db, base


def test_candles_publicados_para_o_universo(tmp_path):
    from scripts.launcher_demo_continuo import (
        ConfigContinuo, _le_candles_dia)
    db, base = _db_candles(tmp_path)
    cfg = ConfigContinuo(
        runner_root=str(tmp_path), runner_commit='a' * 40,
        work_root=str(tmp_path / 'work'), db_path=str(db),
        evidence_path=str(tmp_path / 'ev.json'), pin='demo',
        symbols=('frxEURUSD',))
    candles, _stats = _le_candles_dia(
        cfg, agora=lambda: float(base + 1800))
    # par dos agentes fora de cfg.symbols tambem tem serie
    assert [c[0] for c in candles['frxAUDCAD']] == [base, base + 900]
    assert len(candles) == 25


def test_relay_aceita_candles_do_universo():
    from engine.application.forex_demo_relay import _valida_candles
    from engine.data.forex_universe_20261112 import (
        FOREX_UNIVERSE_20261112)
    valor = {s: [[1000, 1.1, 1.2, 1.0, 1.15]]
             for s in FOREX_UNIVERSE_20261112}
    out = _valida_candles(valor)
    assert out is not None and len(out) == 25


def _work_root(tmp_path):
    root = tmp_path / 'work'
    (root / 'evidence').mkdir(parents=True)
    estado = {
        'schema_version': 1, 'ts_epoch': int(time.time()) - 5,
        'pid': 1, 'status': 'operando', 'conta': 'DEMO',
        'candles': {'frxAUDCAD': [[1000, 1.1, 1.2, 1.0, 1.15]]},
        'stats_dia': {'resultado_dia': 6.91, 'trades_dia': 8,
                      'limite_diario': None, 'parada_automatica': None,
                      'wins_dia': 8, 'losses_dia': 0,
                      'wins_total': 85, 'losses_total': 91}}
    (root / 'state.json').write_text(json.dumps(estado),
                                     encoding='utf-8')
    ciclo = {'symbol': 'frxAUDCAD',
             'votes': {'favor': {'action': 'CALL'}}}
    (root / 'cycle-log.jsonl').write_text(json.dumps(ciclo) + '\n',
                                          encoding='utf-8')
    recibo = {'receipt': {'buy': {'contract_id': 123456789,
                                  'buy_price': 1.0, 'payout': 1.79,
                                  'purchase_time': int(time.time()) - 60}}}
    (root / 'evidence' / 'evidence-1.json').write_text(
        json.dumps(recibo), encoding='utf-8')
    return root


def _cliente(root):
    app = FastAPI()
    add_painel_estatico(app, forex_root=str(root))
    return TestClient(app)


def test_rota_candles_local_repassa_placar(tmp_path):
    cliente = _cliente(_work_root(tmp_path))
    r = cliente.get('/api/forex/candles?symbol=frxAUDCAD')
    assert r.status_code == 200
    sd = r.json()['stats_dia']
    assert sd['wins_dia'] == 8 and sd['losses_dia'] == 0
    assert sd['wins_total'] == 85 and sd['losses_total'] == 91


def test_continuo_local_traz_payout_sem_identificador(tmp_path):
    cliente = _cliente(_work_root(tmp_path))
    r = cliente.get('/api/continuo/status?symbol=frxAUDCAD')
    assert r.status_code == 200
    ub = r.json().get('ultimo_buy') or {}
    assert ub.get('payout') == 1.79
    assert 'contract_id' not in ub
