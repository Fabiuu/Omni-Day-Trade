"""Issue 70 fatia 2b: recibo perdido na race da borda (caso real GBPNZD).

O buy SAI (kernel state 'written'), o frame do recibo NUNCA chega e a
Deriv COMPROU: o portfolio read-only tem EXATAMENTE 1 contrato aberto do
mesmo simbolo na janela da intencao. O runner deve reconciliar read-only
e ADOTAR o contrato (settle normal, sem HALT) em vez de cair em
manual_review_unknown com o par travado.
"""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

import scripts.aceite_1_live_demo as runner  # noqa: E402
from test_aceite1_fixes_driver import _BatchFeed, _run_opcao_b  # noqa: E402


@pytest.mark.asyncio
async def test_recibo_perdido_adota_contrato_da_janela(
        tmp_path, monkeypatch, capsys):
    # Instantes REAIS da janela E=1000800 (padrao do harness v12).
    E = 1000800
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}
    code, buy_at, out = await _run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=(E - 33, E - 3, E + 2, E + 32),
        profit_mode='settled', perder_recibo=True)
    assert len(buy_at) == 1, 'o buy SAIU (a Deriv comprou)'
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    conn = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    row = conn.execute('SELECT state, contract_id FROM order_intents').fetchone()
    conn.close()
    assert row == ('settled', 804), row
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    assert 'recibo_perdido_adotado' in clog


@pytest.mark.asyncio
async def test_recibo_perdido_nao_adota_contrato_de_outro_par(
        tmp_path, monkeypatch, capsys):
    # Mesmo cenario (buy sai, recibo se perde), mas o UNICO contrato aberto
    # no portfolio e de OUTRO par dentro da janela: NUNCA adotar (criterio
    # do dono - contrato aberto a mao ou de outro ciclo). Fica o caminho
    # atual: unknown persiste, so o par bloqueia, nunca reenvio.
    E = 1000800
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}
    code, buy_at, out = await _run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=(E - 33, E - 3, E + 2, E + 32),
        profit_mode='settled', perder_recibo=True,
        simbolo_portfolio='frxGBPNZD')
    assert len(buy_at) == 1, 'o buy SAIU (a Deriv comprou)'
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    assert 'recibo_perdido_adotado' not in clog
    assert 'recibo_perdido_sem_achado' in clog
    conn = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    row = conn.execute('SELECT state, contract_id FROM order_intents').fetchone()
    conn.close()
    assert row == ('unknown', None), row
