"""Itens 6+11 E2E pelo runner: gate payout->confianca exigida (item 6)
e payout cotado vs comprado (item 11), ciclos completos do harness
_run_opcao_b, flag por ENV, sem monkeypatch do aplica."""
import json
import sqlite3

import pytest

import scripts.aceite_1_live_demo as runner
import test_aceite1_fixes_driver as fx
from test_forex_demo_stake_spin_runner import _ciclo_log

BORDA = 1000800


def _feeds(borda):
    return {
        simbolo: fx._BatchFeed([borda - 120], last_rx=borda - 33)
        for simbolo in runner.PAIRS
    }


def _rx(borda):
    return (borda - 33, borda - 3, borda + 2, borda + 32)


async def _ciclo(tmp_path, monkeypatch, capsys, **kw):
    return await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(BORDA),
        rx_schedule=_rx(BORDA), clock_start=BORDA - 30, **kw)


def _motivos(tmp_path):
    return [l.get('gate_reason') for l in _ciclo_log(tmp_path / 'work')]


def _linhas(tmp_path, motivo):
    return [l for l in _ciclo_log(tmp_path / 'work')
            if l.get('gate_reason') == motivo]


def _journal(tmp_path):
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        return con.execute(
            'SELECT contract_id, cotado, comprado, divergente'
            ' FROM payout_comprado_journal').fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        con.close()


def _intents_comprados(tmp_path):
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        return con.execute(
            'SELECT count(*) FROM order_intents'
            ' WHERE contract_id IS NOT NULL').fetchone()[0]
    finally:
        con.close()


def _exige(monkeypatch, valor):
    monkeypatch.setattr(
        runner, 'confianca_exigida', lambda payout, *, piso: valor)


@pytest.mark.asyncio
async def test_t1_conf_abaixo_da_exigida_recusa_sem_buy(
        tmp_path, monkeypatch, capsys):
    """T1 (principal): conf abaixo da exigida do ratio cotado -> recusa
    payout_conf_insuficiente com conf+exigida logados, sem buy."""
    _exige(monkeypatch, 0.999)
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys)
    assert code is not None and out is not None
    assert buy_at == []
    achadas = _linhas(tmp_path, 'payout_conf_insuficiente')
    assert achadas
    assert achadas[0]['approved'] is False
    assert achadas[0]['confianca_exigida'] == 0.999
    assert achadas[0]['confidence'] < 0.999
    assert achadas[0]['payout'] == pytest.approx(1.9)
    assert _intents_comprados(tmp_path) == 0


@pytest.mark.asyncio
async def test_t2_conf_acima_da_exigida_compra(
        tmp_path, monkeypatch, capsys):
    """T2: conf acima da exigida (funcao real) -> compra no harness e
    nenhum evento do item 6."""
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys)
    assert code is not None and out is not None
    assert len(buy_at) >= 1
    motivos = _motivos(tmp_path)
    assert 'payout_conf_insuficiente' not in motivos
    assert 'payout_conf_ausente' not in motivos


@pytest.mark.asyncio
async def test_t3_flag_desligada_comportamento_legado(
        tmp_path, monkeypatch, capsys):
    """T3: ODT_ITEM6_PAYOUT_CONF=0 -> mesmo com exigida absurda o ciclo
    compra e nenhum evento do item 6 e logado."""
    monkeypatch.setenv('ODT_ITEM6_PAYOUT_CONF', '0')
    _exige(monkeypatch, 0.999)
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys)
    assert code is not None and out is not None
    assert len(buy_at) >= 1
    motivos = _motivos(tmp_path)
    assert 'payout_conf_insuficiente' not in motivos
    assert 'payout_conf_ausente' not in motivos


@pytest.mark.asyncio
async def test_t4_piso_175_e_payout_cotado_chegam_na_exigida(
        tmp_path, monkeypatch, capsys):
    """T4: o runner chama confianca_exigida com o payout cotado (1.9) e
    o piso 1.75 (fail-closed do fallback)."""
    chamadas = []
    real = runner.confianca_exigida

    def espiao(payout, *, piso):
        chamadas.append((payout, piso))
        return real(payout, piso=piso)

    monkeypatch.setattr(runner, 'confianca_exigida', espiao)
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys)
    assert code is not None and out is not None
    assert chamadas
    assert chamadas[0][0] == pytest.approx(1.9)
    assert chamadas[0][1] == 1.75


@pytest.mark.asyncio
async def test_t5_payout_comprado_divergente_registra_e_liquida(
        tmp_path, monkeypatch, capsys):
    """T5 (item 11): POC com payout 1.5 vs cotado 1.9 -> settlement
    normal + journal divergente=1 + evento payout_comprado_divergente."""
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys,
        poc_overrides={804: dict(payout=1.5)})
    assert code is not None and out is not None
    assert len(buy_at) >= 1
    assert out['status'] == 'settled'
    linhas = _journal(tmp_path)
    assert len(linhas) == 1

    assert linhas[0][1] == pytest.approx(1.9)
    assert linhas[0][2] == pytest.approx(1.5)
    assert linhas[0][3] == 1
    evs = _linhas(tmp_path, 'payout_comprado_divergente')
    assert evs and evs[0]['payout_comprado'] == pytest.approx(1.5)
    assert evs[0]['payout_cotado'] == pytest.approx(1.9)


@pytest.mark.asyncio
async def test_t6_payout_igual_sem_divergencia_e_parse_ruim_nao_derruba(
        tmp_path, monkeypatch, capsys):
    """T6: payout igual ao cotado -> journal divergente=0 e sem evento."""
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys,
        poc_overrides={804: dict(payout=1.9)})
    assert code is not None and out is not None
    assert len(buy_at) >= 1
    linhas = _journal(tmp_path)
    assert len(linhas) == 1 and linhas[0][3] == 0
    assert 'payout_comprado_divergente' not in _motivos(tmp_path)


@pytest.mark.asyncio
async def test_t7_conf_ausente_loga_evento_e_nao_bloqueia(
        tmp_path, monkeypatch, capsys):
    """T7: caminho sem conf 3B (ODT_MULTI_PAR=0) -> sem gate, compra,
    mas o evento payout_conf_ausente e logado."""
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_ITEM6_PAYOUT_CONF', '1')
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys)
    assert code is not None and out is not None
    assert len(buy_at) >= 1
    ev = _linhas(tmp_path, 'payout_conf_ausente')
    assert ev and ev[0]['approved'] is True
    assert ev[0]['payout'] == pytest.approx(1.9)
    assert 'payout_conf_insuficiente' not in _motivos(tmp_path)


@pytest.mark.asyncio
async def test_t8_payout_do_poc_invalido_nao_derruba_settlement(
        tmp_path, monkeypatch, capsys):
    """T8: payout do POC nao numerico -> sem registro (None-esconde) e
    o settlement segue normal."""
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys,
        poc_overrides={804: dict(payout='abc')})
    assert code is not None and out is not None
    assert out['status'] == 'settled'
    assert _journal(tmp_path) == []


@pytest.mark.asyncio
async def test_t9_linha_legada_nao_ganha_campos_novos_com_flag_on(
        tmp_path, monkeypatch, capsys):
    """T9: com a flag ON, nenhuma linha legada do cycle-log muda: os
    campos novos (contract_id etc.) so passam nos eventos novos."""
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_ITEM6_PAYOUT_CONF', '1')
    code, buy_at, out = await _ciclo(tmp_path, monkeypatch, capsys)
    assert code is not None and out is not None
    leg = _linhas(tmp_path, 'agent_memory_votes_unavailable')
    assert leg
    for linha in leg:
        assert 'contract_id' not in linha
        assert 'confianca_exigida' not in linha
