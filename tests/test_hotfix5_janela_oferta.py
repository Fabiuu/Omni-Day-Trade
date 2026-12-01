"""Guardas da janela diaria de oferta Deriv (hotfix 5, v22x38).

Regra derivada da mensagem da corretora (Driver 16:31, provado no
incidente registrado): forex com duracao <5h bloqueado das
21:00:00 as 23:59:59 UTC, todo dia. O runner pula a borda nesse horario
(skip antes da coleta, gate_reason='fora_de_oferta_janela_diaria') e o
episodio sai limpo, sem decisao, sem intent e sem HALT.
"""
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import scripts.aceite_1_live_demo as runner
import test_aceite1_live_dry_run as dry
from engine.data.deriv_janela_oferta import (
    forex_duracao_curta_bloqueada)


def test_fronteiras_da_janela_utc():
    # 21:00:00 UTC = 18:00 BRT do incidente (epoch 1796072400).
    assert forex_duracao_curta_bloqueada(1796072400) is True
    # Borda do pacote golden (15:45 BRT = 18:45 UTC): livre.
    assert forex_duracao_curta_bloqueada(1796064300) is False
    base = 1795996800  # 30/11/2026 00:00:00 UTC
    assert forex_duracao_curta_bloqueada(base) is False
    assert forex_duracao_curta_bloqueada(base + 20 * 3600 + 3599) is False
    assert forex_duracao_curta_bloqueada(base + 21 * 3600) is True
    assert forex_duracao_curta_bloqueada(base + 86399) is True
    assert forex_duracao_curta_bloqueada(base + 86400) is False


def test_epoch_invalido_falha_fechada():
    for ruim in (None, '21:00', float('nan'), float('inf'), True):
        with pytest.raises(ValueError, match='epoch_invalido'):
            forex_duracao_curta_bloqueada(ruim)


@pytest.mark.asyncio
async def test_borda_na_janela_pula_sem_decisao_sem_intent_sem_halt(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, '_feed_contexts', dry._fake_contexts)
    # Relogio cuja proxima borda cai as 21:15:00 UTC (dentro da janela):
    # tod(t0) = 21:14:30 -> borda 21:15:00.
    clock = {'t': 12 * 86400 + 76470.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        dry._make_role_inputs(clock))

    async def fake_sleep(d):
        if d != 1:
            clock['t'] += max(d, 0.001)
        await asyncio.sleep(0)

    async def fake_pump(feeds, sf):
        return None

    ws_holder = {}
    stop_flag = {'stop': False}
    responder = asyncio.ensure_future(
        dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(
            session_factory=dry._session_factory_with(ws_holder),
            llm_factory=lambda args: dry.FakeLlm(),
            calendar_factory=lambda: None,
            sleep=fake_sleep, feed_pump=fake_pump,
            # Monotonic injetado no relogio falso: o orcamento do
            # episodio (real por padrao) vira deterministico - esgota
            # logo apos a 1a borda pulada, saida rc 8 sem atravessar a
            # meia-noite (fim da janela).
            monotonic=lambda: clock['t'] - (12 * 86400 + 76470.0),
            utc=lambda: clock['t'], now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=lambda: {s: dry.FakeFeed() for s in runner.PAIRS},
            argv=['--aceite1-live-demo', '--service', 'svc',
                  '--username', 'usr', '--pin', 'DOT_TEST',
                  '--llm-service', 'lsvc', '--llm-username', 'lusr',
                  '--db-path', str(tmp_path / 'a.sqlite'),
                  '--work-root', str(tmp_path / 'work'),
                  '--max-minutes', '1'])
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    out = capsys.readouterr().out
    # Saida limpa (launcher segue para o proximo episodio), NUNCA rc 3.
    assert code == 8, out
    log = tmp_path / 'work' / 'cycle-log.jsonl'
    linhas = [json.loads(l) for l in log.read_text().splitlines()
              if l.strip()]
    skips = [l for l in linhas
             if l.get('gate_reason') == 'fora_de_oferta_janela_diaria']
    assert skips, [l.get('gate_reason') for l in linhas]
    # Nada de decisao/ordem/reserva: zero linhas nas tabelas.
    con = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    try:
        assert con.execute('SELECT count(*) FROM decisions'
                           ).fetchone()[0] == 0
        assert con.execute('SELECT count(*) FROM order_intents'
                           ).fetchone()[0] == 0
    finally:
        con.close()
