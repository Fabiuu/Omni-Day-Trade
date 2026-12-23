"""Cadencia por borda: broker, feed, votos e relogio de fixture."""
import json

import pytest

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.orchestrator import Orchestrator
from scripts import aceite_1_live_demo as runner
from tests import test_v22x36zj_cadencia_paralela as base


@pytest.mark.asyncio

def _opt_out_forcadas(tmp_path):
    """Opt-out explicito da engrenagem: este teste prova a mecanica
    da entrada forcada; a chave ligada manda sem quorum pra sombra
    (padrao de fabrica desligado, frente 5), provado em tests/test_sem_quorum_sombra.py."""
    work = tmp_path / 'work'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'config-local.json').write_text(json.dumps(
        {'demo96_sem_entradas_forcadas': False}), encoding='utf-8')


async def test_cadencia_demo_quatro_bordas_sem_teto_global(tmp_path, monkeypatch, capsys):
    _opt_out_forcadas(tmp_path)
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
    # Bug 32: so a borda com votos/quorum compra; bordas sem voto
    # viram sombra, zero ordem forcada.
    assert len(buys) == len(disp) == 1, diag
    assert bordas[0] <= buys[0] <= bordas[0] + 5, diag
    assert disp[0].get('symbol') == ordem[0], diag
    # Analise continua: par ocupado nao sai da fila e empilha na
    # mesma direcao nas bordas seguintes.
    assert not any(r.get('gate_reason') == 'par_ocupado_contrato_aberto'
                   for r in logs), diag
    forcada = [r for r in logs if r.get('approved') and r.get('signal')
               and r.get('desempate') == 'sem_voto']
    assert forcada == [], diag
    assert any(r.get('gate_reason') == 'sem_quorum_sombra'
               for r in logs), diag
    # sem teto global: nenhuma borda pulada por exposicao maxima
    assert not any(r.get('gate_reason') == 'exposicao_maxima_2'
                   for r in logs), diag


@pytest.mark.asyncio
async def test_cadencia_demo_todos_ocupados_empilha_e_segue(
        tmp_path, monkeypatch, capsys):
    _opt_out_forcadas(tmp_path)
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
    # Bug 32: sem voto em nenhuma borda = zero ordens (sombra).
    assert buys == [], diag
    assert not any(row.get('gate_reason') == 'sem_reserva_valida_demo96'
                   for row in logs), diag
    assert sum(row.get('gate_reason') == 'dispatch_validated' for row in logs) == 0, diag
    assert sum(row.get('desempate') == 'sem_voto' and bool(row.get('signal'))
               and row.get('approved') is True
               for row in logs) == 0, diag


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


@pytest.mark.asyncio
@pytest.mark.parametrize("par_unico", [False, True], ids=["dois-elegiveis", "unico-elegivel"])
async def test_multi_a1_grava_recusa_e_retorna_na_borda_seguinte(
        tmp_path, monkeypatch, capsys, par_unico):
    from contextlib import closing
    import sqlite3

    from engine.storage import exposicao_moeda

    e, proxima = base.E, base.E + 900
    alvo, alternativo = 'frxEURUSD', 'frxUSDJPY'
    ordem = (alvo,) if par_unico else (alvo, alternativo)
    ohlc = {'open': 1.0, 'close': 1.1}
    feeds = {s: base.fx._BatchFeed([], last_rx=e - 33) for s in ordem}
    for feed in feeds.values():
        feed.append_bar(e - 120, ohlc)

    def ranking(args, symbols, feeds, *, ranking_borda, **kw):
        ranking_borda.extend(s for s in ordem if s in symbols)
        return list(ranking_borda)

    exposicao_pre_retorno = []

    def exposicao(db, conta, symbol, _direcao, *_args):
        assert conta == 'DEMO'
        recusado = symbol == alvo and feeds[symbol].last_candles_rx < proxima - 95
        if symbol == alvo and not recusado:
            with closing(sqlite3.connect(db)) as conn:
                abertas = conn.execute(
                    'SELECT s.symbol FROM order_intents oi '
                    'JOIN decisions d ON d.id=oi.decision_id JOIN signals s ON s.id=d.signal_id '
                    "WHERE oi.state IN ('intent', 'unknown', 'bought_unrecorded', 'bought') "
                    'ORDER BY s.symbol').fetchall()
                exposicao_pre_retorno.append((abertas, exposicao_moeda._mapa_exposicao(
                    conn, conta, incluir_intent=True)))
        return not recusado, 'exposicao_moeda' if recusado else None

    reservas = []
    reservar = runner.reserve_from_quote_multi

    def reserva_multi(**kw):
        symbol = kw['cotacao']['symbol']
        reservas.append((symbol, kw['cotacao']['ident'][3]))
        return reservar(**kw)

    # Usa o default multi do build; a prova de ordem/quantidade abaixo
    # garante que o primeiro cenario percorreu o caminho multi de fato.
    monkeypatch.setenv(exposicao_moeda.FLAG_EXPOSICAO_MOEDA, '1')
    monkeypatch.setattr(runner, '_ordem_borda_ciclo', ranking)
    monkeypatch.setattr(runner, 'reserve_from_quote_multi', reserva_multi)
    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', exposicao)
    rx = tuple(edge + delta for edge in (e, proxima)
               for delta in (-95, -83, -63, -33, -3, 2, 32))
    code, buys, out = await base.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds, rx_schedule=rx,
        bar_schedule=((proxima - 83, proxima - 145, ohlc),),
        poc_overrides={804: {'sell_time': proxima + 30}}, stop_at_clock=proxima + 120,
        extra_argv=('--perfil-demo-96', '--universo-forex-25', '--excluir-symbols',
                    ','.join(sorted(FOREX_UNIVERSE_20261112 - set(ordem))), '--max-minutes', '25'))
    work = tmp_path / 'work'
    path = work / 'cycle-log.jsonl'
    logs = [json.loads(line) for line in path.read_text().splitlines()]
    evidencia = [{k: r.get(k) for k in ('symbol', 'cycle_id', 'gate_reason')}
                 for r in logs if r.get('gate_reason') in ('exposicao_moeda', 'dispatch_validated')]
    diag = (code, buys, reservas, evidencia)
    recusas = [r for r in logs if r.get('gate_reason') == 'exposicao_moeda']
    assert len(recusas) == 1, diag
    recusa = recusas[0]
    assert recusa['symbol'] == alvo, diag
    assert not any(k.lower().replace('_', '') in ('contractid', 'loginid') for k in recusa), diag
    idx_recusa = logs.index(recusa)
    coletas_alvo = [(i, r) for i, r in enumerate(logs)
                    if r.get('symbol') == alvo and r.get('gate_reason') == 'collect_window']
    indice_coleta, coleta = max(((i, r) for i, r in coletas_alvo if i < idx_recusa),
                              key=lambda item: item[0], default=(-1, {}))
    assert indice_coleta >= 0, diag
    primeiro_ciclo = coleta['cycle_id']
    assert float(primeiro_ciclo.rsplit(':', 1)[-1]) == e, diag
    assert coleta['ts_epoch'] <= recusa['ts_epoch'] <= e + 5, diag
    assert any(i > idx_recusa and float(r['cycle_id'].rsplit(':', 1)[-1]) == proxima
               for i, r in coletas_alvo), diag
    if not par_unico:
        assert recusa['approved'] is False and recusa['cycle_id'] == primeiro_ciclo, diag

    disp = [r for r in logs if r.get('gate_reason') == 'dispatch_validated']
    despacho_alvo, = [r for r in disp if r['symbol'] == alvo]
    assert despacho_alvo['cycle_id'] != primeiro_ciclo, diag
    assert float(despacho_alvo['cycle_id'].rsplit(':', 1)[-1]) == proxima, diag
    assert [r for r in reservas if r[1] == e * 1000] == (
        [] if par_unico else [(alternativo, e * 1000)]), diag
    esperado_abertas = [] if par_unico else [(alternativo,)]
    assert exposicao_pre_retorno, diag
    assert all(abertas == esperado_abertas and 'EUR' not in mapa
               for abertas, mapa in exposicao_pre_retorno), diag
    # A borda seguinte pode ter uma fila menor: o contrato e retomar a
    # compra, nao forcar o mesmo orquestrador quando so ha um candidato.
    with closing(sqlite3.connect(tmp_path / 'a.sqlite')) as conn:
        intents = conn.execute(
            'SELECT s.symbol, oi.created_ms, oi.contract_id FROM order_intents oi '
            'JOIN decisions d ON d.id=oi.decision_id JOIN signals s ON s.id=d.signal_id '
            'ORDER BY oi.created_ms').fetchall()
    # Empilha: alternativo compra de novo na borda seguinte.
    esperados = [alvo] if par_unico else [alternativo, alvo, alternativo]
    bordas = (proxima,) if par_unico else (e, proxima, proxima)
    assert [s for s, _, _ in intents] == esperados, diag
    assert all((edge - 5) * 1000 <= ms < (edge + 5) * 1000 and cid is not None
               for edge, (_, ms, cid) in zip(bordas, intents)), diag
    if not par_unico:
        timing = [r for r in logs if r.get('gate_reason') == 'dispatch_timing']
        assert any(r['symbol'] == alternativo and r['ordem_borda'] == 1 and r['n_borda'] == 2
                   for r in timing), diag
    assert [r['symbol'] for r in disp] == esperados, diag
    assert len(buys) == len(disp) == len(bordas) == out['orders_sent'], diag
    assert all(edge <= instante <= edge + 5 for edge, instante in zip(bordas, buys)), diag
    assert not (work / 'HALT_SISTEMA').exists(), diag


@pytest.mark.asyncio
@pytest.mark.parametrize('liquidadas', [0, 1, 2], ids=['antes', 'entre', 'depois'])
async def test_resumo_stop_conta_recibos_persistidos(
        tmp_path, monkeypatch, capsys, liquidadas):
    import asyncio

    e, proxima = base.E, base.E2
    liquidar = set((804, 805)[:liquidadas])
    por_borda = ('frxEURUSD', 'frxUSDJPY')

    def ranking(args, symbols, feeds, *, utc, ranking_borda, **kwargs):
        symbol = por_borda[utc() >= proxima - 90]
        ranking_borda.append(symbol)
        return [symbol]

    monkeypatch.setattr(runner, '_ordem_borda_ciclo', ranking)
    ambas_iniciadas = asyncio.Event()
    manter_aberto = asyncio.Event()
    iniciadas = set()
    concluidas = set()
    canceladas = set()
    no_stop = []
    settle = runner._settle_contrato_paralelo

    def pede_stop_se_pronto(deps):
        if iniciadas == {804, 805} and concluidas == liquidar and not no_stop:
            no_stop.append(base._intents(tmp_path / 'a.sqlite'))
            (deps['work_root'] / 'STOP').touch()

    async def liquida_controlada(**deps):
        cid = deps['kernel'].contract_id
        iniciadas.add(cid)
        if iniciadas == {804, 805}:
            ambas_iniciadas.set()
        pede_stop_se_pronto(deps)
        try:
            await ambas_iniciadas.wait()
            if cid not in liquidar:
                await manter_aberto.wait()
            resultado = await settle(**deps)
            assert resultado == 'settled'
            concluidas.add(cid)
            pede_stop_se_pronto(deps)
            return resultado
        except asyncio.CancelledError:
            canceladas.add(cid)
            raise

    monkeypatch.setattr(runner, '_settle_contrato_paralelo', liquida_controlada)
    rc, compras, resumo = await base.fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=base._feeds(),
        rx_schedule=base._rx_ate(e, proxima),
        bar_schedule=((proxima - 33, e + 780),),
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    esperados = {cid: 'settled' if cid in liquidar else 'bought_unrecorded'
                 for cid in (804, 805)}
    assert iniciadas == {804, 805}
    assert concluidas == liquidar and canceladas == {804, 805} - liquidar
    assert no_stop == [esperados]
    assert base._intents(tmp_path / 'a.sqlite') == esperados
    assert len(compras) == 2
    assert e <= compras[0] < e + 2 and proxima <= compras[1] < proxima + 2
    # O STOP nao muda a precedencia ja existente de um desfecho settled.
    assert (rc, resumo['status']) == ((0, 'settled') if liquidadas else (4, 'stopped_by_owner'))
    assert resumo['orders_sent'] == 2, resumo
