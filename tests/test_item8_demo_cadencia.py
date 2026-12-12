"""Cadencia por borda: broker, feed, votos e relogio de fixture."""
import json

import pytest

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.orchestrator import Orchestrator
from scripts import aceite_1_live_demo as runner
from tests import test_v22x36zj_cadencia_paralela as base


@pytest.mark.asyncio
async def test_cadencia_demo_quatro_bordas_sem_furar_teto(tmp_path, monkeypatch, capsys):
    e = base.E
    bordas = tuple(e + i * 900 for i in range(4))
    ordem = ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')
    votos = Orchestrator.collect_forex_votes

    async def coleta(self, candidate, **kw):
        dados = await votos(self, candidate, **kw)
        symbol = next(iter(kw['eligible_symbols']))
        if feeds[symbol].last_candles_rx >= bordas[1] - 95 or symbol != ordem[0]:
            return {**dados, 'records': {}, 'received_mono': {}}
        return dados

    def ranking(args, symbols, feeds, *, ranking_borda, **kw):
        ranking_borda.extend(s for s in ordem if s in symbols)
        return list(ranking_borda)

    monkeypatch.setattr(Orchestrator, 'collect_forex_votes', coleta)
    monkeypatch.setattr(runner, '_ordem_borda_ciclo', ranking)
    ohlc = {'open': 1.0, 'close': 1.1}
    feeds = {s: base.fx._BatchFeed([], last_rx=e-33) for s in ordem}
    for feed in feeds.values():
        feed.append_bar(e - 120, ohlc)
    schedule = tuple((edge - 83, edge - 145, ohlc) for edge in bordas[1:])
    rx = tuple(edge + delta for edge in bordas for delta in (-95, -83, -63, -33, -3, 2, 32))
    tarde = {804: {'sell_time': bordas[2] - 120},
             805: {'sell_time': bordas[3] + 30},
             806: {'sell_time': bordas[3] + 30}}
    code, buys, out = await base.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=rx, bar_schedule=schedule,
        poc_overrides=tarde, stop_at_clock=bordas[3] + 120,
        extra_argv=('--perfil-demo-96', '--universo-forex-25',
                    '--excluir-symbols', ','.join(sorted(FOREX_UNIVERSE_20261112 - set(ordem))), '--max-minutes', '50'))
    path = tmp_path / 'work' / 'cycle-log.jsonl'
    logs = [json.loads(l) for l in path.read_text().splitlines()]
    disp = [r for r in logs if r.get('gate_reason') == 'dispatch_validated']
    diag = (code, buys, out, base._resumo_cycle_log(path.read_text()))
    assert len(buys) == len(disp) == 3, diag
    assert all(edge <= sent <= edge + 5 for edge, sent in zip(bordas, buys)), diag
    assert disp[0].get('symbol') == ordem[0], diag
    assert disp[1].get('symbol') == ordem[1], diag
    assert any(r.get('gate_reason') == 'par_ocupado_contrato_aberto'
               and r.get('symbol') == ordem[0] and bordas[1] - 90 <= r['ts_epoch'] < bordas[1]
               for r in logs), diag
    forcada = [r for r in logs if r.get('approved') and r.get('signal')
               and r.get('desempate') == 'sem_voto']
    assert len(forcada) == 2 and all(r.get('quorum') == 0 for r in forcada), diag
    assert any(r.get('gate_reason') == 'exposicao_maxima_2' and
               r.get('borda_epoch') == bordas[3] and r.get('reavaliando')
               for r in logs), diag
    assert any(r.get('gate_reason') == 'sem_reserva_valida_demo96' and
               r.get('borda_epoch') == bordas[3] and
               r.get('motivo_vaga') == 'exposicao_maxima_2' for r in logs), diag


@pytest.mark.asyncio
async def test_cadencia_demo_todos_ocupados_pula_e_retorna_na_borda_seguinte(
        tmp_path, monkeypatch, capsys):
    e = base.E
    bordas = (e, e + 900, e + 1800)
    symbol = 'frxEURUSD'
    ohlc = {'open': 1.0, 'close': 1.1}
    feed = base.fx._BatchFeed([], last_rx=e - 33)
    feed.append_bar(e - 120, ohlc)

    coleta_real = Orchestrator.collect_forex_votes

    async def sem_voto(self, candidate, **kw):
        saida = await coleta_real(self, candidate, **kw)
        return {**saida, 'records': {}, 'received_mono': {}}

    monkeypatch.setattr(Orchestrator, 'collect_forex_votes', sem_voto)
    rx = tuple(edge + delta for edge in bordas for delta in (-95, -83, -63, -33, -3, 2, 32))
    barras = tuple((edge - 83, edge - 145, ohlc) for edge in bordas[1:])
    code, buys, out = await base.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds={symbol: feed}, rx_schedule=rx,
        bar_schedule=barras, poc_overrides={804: {'sell_time': bordas[1] + 100}},
        stop_at_clock=bordas[2] + 120,
        extra_argv=('--perfil-demo-96', '--universo-forex-25', '--excluir-symbols',
                    ','.join(sorted(FOREX_UNIVERSE_20261112 - {symbol})), '--max-minutes', '36'))
    path = tmp_path / 'work' / 'cycle-log.jsonl'
    logs = [json.loads(line) for line in path.read_text().splitlines()]
    diag = (code, buys, out, base._resumo_cycle_log(path.read_text()))
    assert len(buys) == 2, diag
    assert all(edge <= buy <= edge + 5 for edge, buy in zip(bordas[::2], buys)), diag
    assert any(row.get('borda_epoch') == bordas[1] and
               row.get('gate_reason') == 'sem_reserva_valida_demo96' and
               row.get('motivo_vaga') == 'nenhum_par_elegivel' and
               row.get('contratos_abertos') == 1 for row in logs), diag
    assert sum(row.get('gate_reason') == 'dispatch_validated' for row in logs) == 2, diag
    assert sum(row.get('desempate') == 'sem_voto' and bool(row.get('signal'))
               and row.get('approved') is True and row.get('quorum') == 0
               for row in logs) == 2, diag


@pytest.mark.asyncio
async def test_cadencia_le_relogio_do_cenario_e_nao_relogio_do_host(
        tmp_path, monkeypatch, capsys):
    import asyncio
    import time
    from types import SimpleNamespace

    def relogio_real_proibido():
        pytest.fail('o harness consultou o monotonic real do host')

    monkeypatch.setattr(base.fx, 'time', SimpleNamespace(
        time=time.time, monotonic=relogio_real_proibido))

    async def stub_run(*, utc, now_ms, monotonic, sleep, **kwargs):
        origem_utc = utc()
        origem_mono = monotonic()
        assert origem_mono == origem_utc
        # O poll concorrente nao pode adiantar a validade do intent.
        poll = asyncio.create_task(sleep(3))
        await asyncio.sleep(0)
        await sleep(2.5)
        assert not poll.done()
        assert utc() == origem_utc + 2.5
        assert monotonic() == origem_mono + 2.5
        assert now_ms() == int(utc() * 1000)
        await sleep(0.5)
        await poll
        assert utc() == origem_utc + 3
        print('{}')
        return 0

    monkeypatch.setattr(runner, 'run', stub_run)
    code, buys, _ = await base.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds={})
    assert code == 0 and buys == []


@pytest.mark.asyncio
async def test_intent_fresco_com_clock_congelado_entre_validacao_e_envio(
        tmp_path, monkeypatch, capsys):
    import asyncio
    from engine.application.forex_demo_dispatch_kernel import create_demo_dispatch_kernel
    from test_forex_demo_dispatch_kernel import setup
    from test_forex_decision_evidence import NOW
    from test_forex_session_net_risk import risk

    async def stub_run(*, now_ms, sleep, **kwargs):
        con, ctx, binding, _, ws, boundary, args, _ = await setup(tmp_path)
        try:
            kernel = create_demo_dispatch_kernel(
                enabled=True, conn=con, binding=binding, context=ctx,
                risk=risk(), boundary=boundary, ws=ws,
                evidence_provider=lambda agora: dict(args, now_ms=agora),
                session_guard=lambda *_: True, utc_ms=now_ms, request_id=7)
            assert now_ms() == NOW and kernel._guard() is True
            # Poll solicita 3 s, mais que a idade maxima do intent.
            # Ceder ao loop nao autoriza nenhum avanco do cenario.
            poll = asyncio.create_task(sleep(3))
            try:
                for _ in range(4):
                    await asyncio.sleep(0)
                assert not poll.done() and now_ms() == NOW
                resultado = await kernel.dispatch_once()
                assert resultado['status'] == 'written_unknown_awaiting_receipt'
                assert con.execute('SELECT state FROM order_intents').fetchone() == ('unknown',)
                assert len(ws.transport.sent) == 1 and now_ms() == NOW
            finally:
                poll.cancel()
                await asyncio.gather(poll, return_exceptions=True)
        finally:
            con.close()
        print('{}')
        return 0

    monkeypatch.setattr(runner, 'run', stub_run)
    code, buys, _ = await base.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds={}, clock_start=NOW / 1000)
    assert code == 0 and not buys


@pytest.mark.asyncio
async def test_poll_no_envio_nao_expira_intent_a_um_ms_do_limite(
        tmp_path, monkeypatch, capsys):
    import asyncio
    from dataclasses import replace

    from engine.application.forex_demo_dispatch_kernel import create_demo_dispatch_kernel
    from test_forex_demo_dispatch_kernel import setup
    from test_forex_decision_evidence import NOW
    from test_forex_session_net_risk import risk

    async def stub_run(*, now_ms, sleep, **kwargs):
        con, ctx, binding, _, ws, boundary, args, _ = await setup(tmp_path)
        try:
            # Evidencia valida mesmo se a corrida voltar: so o TTL deve recusar.
            args['source_stamps'] = tuple(replace(s, expires_ms=NOW + 6000)
                                          for s in args['source_stamps'])
            kernel = create_demo_dispatch_kernel(
                enabled=True, conn=con, binding=binding, context=ctx,
                risk=risk(), boundary=boundary, ws=ws,
                evidence_provider=lambda agora: dict(args, now_ms=agora),
                session_guard=lambda *_: True, utc_ms=now_ms, request_id=7)
            assert now_ms() == binding.created_ms == NOW
            assert kernel._guard() is True

            poll_no_envio = asyncio.Event()
            poll_pediu_avanco = asyncio.Event()
            write_once = type(boundary).write_once

            async def poll():
                await poll_no_envio.wait()
                poll_pediu_avanco.set()
                await sleep(3)

            async def envio_com_espera(self, **deps):
                assert self is boundary
                # Intercala o poll com uma espera da principal DENTRO do dispatch,
                # antes da boundary real, sem quebrar sua secao sincrona.
                assert not ws.transport.sent
                poll_no_envio.set()
                await sleep(1.999)
                assert poll_pediu_avanco.is_set()
                try:
                    return await write_once(self, **deps)
                except ValueError as exc:
                    exc.add_note(f"idade_ms={now_ms() - binding.created_ms}, "
                                 f"frames={len(ws.transport.sent)}")
                    raise

            monkeypatch.setattr(type(boundary), 'write_once', envio_com_espera)
            concorrente = asyncio.create_task(poll())
            try:
                resultado = await kernel.dispatch_once()
                assert resultado['status'] == 'written_unknown_awaiting_receipt'
                assert now_ms() == NOW + 1999 and not concorrente.done()
                assert con.execute('SELECT state FROM order_intents').fetchone() == ('unknown',)
                assert len(ws.transport.sent) == 1
            finally:
                concorrente.cancel()
                await asyncio.gather(concorrente, return_exceptions=True)
        finally:
            con.close()
        print('{}')
        return 0

    monkeypatch.setattr(runner, 'run', stub_run)
    code, buys, _ = await base.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds={}, clock_start=NOW / 1000)
    assert code == 0 and not buys
