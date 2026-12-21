"""Item 15 E2E pelo runner (fila BLK1120): confirma o desenho vigente
da reducao de stake por streak (#149) JUNTO com o spin do 1c (#207),
SEM monkeypatch do aplica - flag por ENV, perdas reais liquidadas no
DB, ciclos completos do runner.

Desenho confirmado (nada de producao muda): flag ON + streak ativo =
o runner RECUSA o ciclo (streak_stake_diverge, fail-closed) e a
recusa conta no spin do 1c (3a = HALT_SISTEMA). Decisao L2761: forex
com stake fixo - o buy sai SEMPRE a stake_decisao (pin AST existente:
test_run_kernel_price_stake_decisao) ou nao sai (T5 vermelho).
"""
import json
import sqlite3

import pytest

import scripts.aceite_1_live_demo as runner
import test_aceite1_fixes_driver as fx
from test_forex_demo_stake_spin_runner import _ciclo_log
from engine.application.forex_demo_stake_spin import MOTIVO_PARADA_STAKE
from tests.helpers.db_real import abre_db_real

BORDA = 1000800


def _feeds(borda):
    return {
        simbolo: fx._BatchFeed([borda - 120], last_rx=borda - 33)
        for simbolo in runner.PAIRS
    }


def _rx(borda):
    return (borda - 33, borda - 3, borda + 2, borda + 32)


def _seed_ops(db_path, ops, inicio=1):
    """Semeia ops liquidadas DEMO (da mais ANTIGA para a mais RECENTE)
    no DB do runner; cria o schema real se o arquivo nao existe."""
    if db_path.exists():
        con = sqlite3.connect(str(db_path))
    else:
        con = abre_db_real(str(db_path))
    try:
        if inicio == 1:
            con.execute(
                "INSERT INTO signals(id,symbol,epoch,regime,indicators,"
                "conta) VALUES (1,'frxEURUSD',1,'test','{}','DEMO')")
        for i, (status, settle) in enumerate(ops, start=inicio):
            con.execute(
                "INSERT INTO decisions(id,signal_id,direction,payout,"
                "duration_s,approved,stake,reasons,conta)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (i, 1, 'CALL', 0.95, 60, 1, 1.0, '[]', 'DEMO'))
            con.execute(
                "INSERT INTO orders(id,decision_id,contract_id,buy_price,"
                "epoch_open,duration_s,status) VALUES (?,?,?,?,?,?,?)",
                (i, i, 1000 + i, 1.0, settle - 60, 60, status))
        con.commit()
    finally:
        con.close()


def _contador(tmp_path):
    return json.loads(
        (tmp_path / 'work' / 'stake_diverge_consecutivas.json')
        .read_text(encoding='utf-8'))


async def _ciclo(tmp_path, monkeypatch, capsys, borda):
    return await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(borda),
        rx_schedule=_rx(borda), clock_start=borda - 30)


@pytest.mark.asyncio
async def test_reducao_real_recusa_ciclo_com_journal(
        tmp_path, monkeypatch, capsys):
    """T1: flag ON por ENV + 3 perdas reais no DB -> o runner recusa o
    ciclo (streak_stake_diverge), SEM monkeypatch do aplica, com o
    journal de->para exato e o contador do 1c avancando."""
    monkeypatch.setenv('ODT_FLAG_STREAK_STAKE', '1')
    _seed_ops(tmp_path / 'a.sqlite',
              [('lost', BORDA - 300), ('lost', BORDA - 200),
               ('lost', BORDA - 100)])
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys, BORDA)
    assert code is not None and out is not None
    assert buy_at == []
    linhas = _ciclo_log(tmp_path / 'work')
    assert any(
        linha.get('gate_reason') == 'streak_stake'
        and linha.get('stake_de') == '1'
        and linha.get('stake_para') == '0.50'
        and linha.get('streak_perdas') == 3
        and linha.get('stake_piso_minimo') is False
        for linha in linhas)
    assert any(linha.get('gate_reason') == 'streak_stake_diverge'
               for linha in linhas)
    # sem trava de perna, os 3 candidatos sao recusados na mesma
    # borda: contador chega a 3 e o HALT do 1c dispara ja neste ciclo
    assert _contador(tmp_path) == {'consecutivas': 3}
    assert (tmp_path / 'work' / 'HALT_SISTEMA').exists()


@pytest.mark.asyncio
async def test_tres_recusas_reais_disparam_halt_sistema(
        tmp_path, monkeypatch, capsys):
    """T2: com o streak REAL ativo, as 3 recusas da borda (3 candidatos
    sem trava de perna) encerram o DEMO com o HALT_SISTEMA do 1c ja no
    1o boot, e o 2o boot segue parado pelo HALT persistido."""
    monkeypatch.setenv('ODT_FLAG_STREAK_STAKE', '1')
    _seed_ops(tmp_path / 'a.sqlite',
              [('lost', BORDA - 300), ('lost', BORDA - 200),
               ('lost', BORDA - 100)])
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys, BORDA)
    assert code == 4 and out is not None and buy_at == []
    assert out['status'] == 'halt_sistema'
    assert _contador(tmp_path) == {'consecutivas': 3}
    assert (tmp_path / 'work' / 'HALT_SISTEMA').exists()
    borda2 = BORDA + runner.DURATION_S
    code2, buy_at2, out2 = await _ciclo(
        tmp_path, monkeypatch, capsys, borda2)
    assert code2 == 4 and buy_at2 == []
    dados = json.loads(
        (tmp_path / 'work' / 'HALT_SISTEMA').read_text(encoding='utf-8'))
    assert dados['motivo'] == MOTIVO_PARADA_STAKE
    assert out2['status'] == 'halt_sistema'
    assert _contador(tmp_path) == {'consecutivas': 3}
    assert any(linha.get('gate_reason') == MOTIVO_PARADA_STAKE
               for linha in _ciclo_log(tmp_path / 'work'))


@pytest.mark.asyncio
async def test_vitoria_quebra_streak_e_compra_cheia(
        tmp_path, monkeypatch, capsys):
    """T3: uma vitoria mais recente quebra o streak -> o ciclo compra
    com o stake fixo cheio e o contador do 1c zera."""
    monkeypatch.setenv('ODT_FLAG_STREAK_STAKE', '1')
    _seed_ops(tmp_path / 'a.sqlite',
              [('lost', BORDA - 400), ('lost', BORDA - 300),
               ('lost', BORDA - 200), ('won', BORDA - 50)])
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys, BORDA)
    assert code is not None and out is not None
    assert len(buy_at) >= 1
    linhas = _ciclo_log(tmp_path / 'work')
    assert not any(linha.get('gate_reason') == 'streak_stake_diverge'
                   for linha in linhas)
    assert not any(linha.get('gate_reason') == 'streak_stake'
                   for linha in linhas)
    assert _contador(tmp_path) == {'consecutivas': 0}
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        stakes = [r[0] for r in con.execute(
            'SELECT d.stake FROM decisions d JOIN order_intents oi'
            ' ON oi.decision_id = d.id WHERE d.id > 4'
            ' AND oi.contract_id IS NOT NULL').fetchall()]
        reduzidas = con.execute(
            'SELECT count(*) FROM decisions WHERE stake > 0'
            ' AND stake < 1').fetchone()[0]
    finally:
        con.close()
    assert stakes and all(float(s) == 1.0 for s in stakes)
    assert reduzidas == 0


@pytest.mark.asyncio
async def test_janela_expirada_base_restaurada(
        tmp_path, monkeypatch, capsys):
    """T4: passadas as DUAS janelas (1h E 5 edges desde a ativacao), a
    base volta mesmo com 8 perdas seguidas: o ciclo compra a stake
    cheio e o contador do 1c zera."""
    monkeypatch.setenv('ODT_FLAG_STREAK_STAKE', '1')
    base = BORDA - 3900
    _seed_ops(tmp_path / 'a.sqlite',
              [('lost', base + 100 * i) for i in range(8)])
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys, BORDA)
    assert code is not None and out is not None
    assert len(buy_at) >= 1
    linhas = _ciclo_log(tmp_path / 'work')
    assert not any(linha.get('gate_reason') == 'streak_stake_diverge'
                   for linha in linhas)
    assert not any(linha.get('gate_reason') == 'streak_stake'
                   for linha in linhas)
    assert _contador(tmp_path) == {'consecutivas': 0}


@pytest.mark.asyncio
async def test_vermelho_forex_stake_do_buy_identico_com_flag_on(
        tmp_path, monkeypatch, capsys):
    """T5 (vermelho, decisao L2761): com a flag ON e streak ativo, o
    stake enviado ao buy no forex e IDENTICO ao fixo da engrenagem -
    ou o ciclo compra a stake_decisao (pin AST existente:
    test_run_kernel_price_stake_decisao) ou recusa (bloqueio de
    entrada). NUNCA existe decisao persistida a stake reduzido."""
    monkeypatch.setenv('ODT_FLAG_STREAK_STAKE', '1')
    _seed_ops(tmp_path / 'a.sqlite',
              [('lost', BORDA - 300), ('lost', BORDA - 200),
               ('lost', BORDA - 100)])
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys, BORDA)
    assert code is not None and out is not None
    assert buy_at == []
    assert any(linha.get('gate_reason') == 'streak_stake_diverge'
               for linha in _ciclo_log(tmp_path / 'work'))
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        prox = max(con.execute('SELECT COALESCE(MAX(id), 0)'
                               ' FROM decisions').fetchone()[0],
                   con.execute('SELECT COALESCE(MAX(id), 0)'
                               ' FROM orders').fetchone()[0]) + 1
    finally:
        con.close()
    _seed_ops(tmp_path / 'a.sqlite', [('won', BORDA - 50)], inicio=prox)
    # as 3 recusas da 1a borda dispararam o HALT_SISTEMA; o dono limpa
    # o HALT apos revisao para o ciclo seguinte poder comprar
    halt = tmp_path / 'work' / 'HALT_SISTEMA'
    assert halt.exists()
    halt.unlink()
    borda2 = BORDA + runner.DURATION_S
    code2, buy_at2, out2 = await _ciclo(
        tmp_path, monkeypatch, capsys, borda2)
    assert code2 is not None and out2 is not None
    assert len(buy_at2) >= 1
    assert _contador(tmp_path) == {'consecutivas': 0}
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        stakes = [r[0] for r in con.execute(
            'SELECT d.stake FROM decisions d JOIN order_intents oi'
            ' ON oi.decision_id = d.id'
            ' WHERE oi.contract_id IS NOT NULL').fetchall()]
        reduzidas = con.execute(
            'SELECT count(*) FROM decisions WHERE stake > 0'
            ' AND stake < 1').fetchone()[0]
    finally:
        con.close()
    assert stakes and all(float(s) == 1.0 for s in stakes)
    assert reduzidas == 0
