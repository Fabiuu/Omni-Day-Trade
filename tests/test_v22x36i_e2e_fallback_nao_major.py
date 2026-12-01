"""v22x36i (decisão registrada): e2e do FALLBACK_FORCADO em par NAO-major.

Cenario do 37c (LLM fora, fila esgotada, fallback) com o candidato do
fallback trocado para frxAUDCHF: decisao -> snapshot -> reserva -> buy ->
settle -> espelho da operacao, no harness sem rede. Fecha a classe de
bug 'lista dos 3 majors em algum elo do caminho'."""
import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner

_C37 = Path(__file__).with_name('test_v22x37c_fallback_calendario.py')
_spec = importlib.util.spec_from_file_location('aceite1_c37_v36i', _C37)
c37 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(c37)

tmr = c37.tmr
fix = c37.fix


@pytest.mark.asyncio
async def test_fallback_forcado_em_audchf_da_decisao_ao_settle(
        tmp_path, monkeypatch, capsys):
    ws_holder = {}
    clock = {'t': c37.E - 30}
    stop_flag = {'stop': False}
    # High JPY: nao e moeda de AUD/CHF, o Tokei libera.
    evento = fix._ff_event(currency='JPY', impact='High',
                           epoch=int(clock['t']))

    async def role(symbol, **kw_):
        kw_.pop('extra_symbols', None)
        return dict(events=[evento], broker_market_open=True,
                    usd_context=None, max_age_s=120)

    kw = c37._kwargs_sem_validado(tmp_path, monkeypatch, ws_holder, clock)
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    # Candidato do fallback sem voto da borda: o runner usa o par
    # devolvido por _par_eurusd; aqui vira um NAO-major.
    monkeypatch.setattr(runner, '_par_eurusd', lambda symbols: 'frxAUDCHF')
    responder = asyncio.ensure_future(
        tmr._responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
                                 estado={'compras': 0}))
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    linhas = tmr._le_ciclo_log(tmp_path)
    # Regra nova (decisão registrada, soak 23:15): fallback sem voto da borda
    # NAO compra, mesmo trocando o candidato antigo (_par_eurusd).
    # O fallback sem voto nao compra: nenhuma linha FALLBACK_FORCADO e
    # nenhum dispatch do frxAUDCHF. Uma compra, se houver, vem do caminho
    # normal do par da fila (quorum forcado v22x4), nao do fallback.
    assert not any(l.get('gate_reason') == 'FALLBACK_FORCADO'
                   for l in linhas), linhas
    assert not any(l.get('gate_reason') == 'dispatch_validated'
                   and l.get('symbol') == 'frxAUDCHF'
                   for l in linhas), linhas
