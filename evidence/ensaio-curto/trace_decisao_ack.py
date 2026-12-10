"""Timebox: 10 bordas independentes, 3 envios simulados por borda."""
import asyncio
import inspect
import json
import os
import time
from pathlib import Path

import pytest
from websockets.protocol import OPEN
from websockets.server import ServerProtocol

from engine.application.borda_fases import BordaFases
from engine.data.deriv_demo_readonly import DemoReadOnlySession
from engine.risk.manager import RiskManager
from tests import test_item8_e2e_pesado as fixture


@pytest.mark.parametrize('episode', range(10))
@pytest.mark.asyncio
async def test_perfil_decisao_ate_ack(episode, tmp_path, monkeypatch, capsys):
    timings, parsers, task_symbol, rows = {}, {}, {}, []
    sent_by_req, queued_by_req = {}, {}
    responses = {}
    run_multi = fixture._run_multi
    server_send = ServerProtocol.send_text
    persist = fixture.runner._persist_decision
    signal_ready = {}
    orig_plan = fixture.runner.executar_borda_async
    orig_quote = fixture.runner.prepare_quote_multi
    orig_risk = RiskManager.reserve_forex_intent
    orig_ack = DemoReadOnlySession._await_incoming_message
    a1_wait = BordaFases._espera_relogio
    mode = os.environ.get('ODT_TRACE_CLOCK', 'normal')

    async def on_plan(candidatos, *args, **kwargs):
        original_apply = kwargs['aplicar']
        stamp = time.perf_counter_ns()
        async def apply(reserva, fase=None):
            signal_ready[reserva['symbol']] = stamp
            return await original_apply(reserva, fase)
        kwargs['aplicar'] = apply
        return await orig_plan(candidatos, *args, **kwargs)

    async def on_quote(*a, **kw):
        d = timings[task_symbol[asyncio.current_task()]]
        d['proposta_inicio'] = time.perf_counter_ns()
        result = await orig_quote(*a, **kw)
        d['proposta_fim'] = time.perf_counter_ns()
        return result

    def on_risk(risk, *args, **kw):
        d = timings[kw['symbol']]
        d['risco_inicio'] = time.perf_counter_ns()
        result = orig_risk(risk, *args, **kw)
        d['risco_fim'] = time.perf_counter_ns()
        return result

    async def on_ack(session, **kw):
        raw = await orig_ack(session, **kw)
        msg = json.loads(raw)
        if msg.get('msg_type') == 'buy':
            accepted_by_req[msg['req_id']] = time.perf_counter_ns()
        return raw

    async def on_clock(fases, target):
        if not abs(target - (fases.entry_s - fases.a1_antes_s)) < 1e-6:
            return await a1_wait(fases, target)
        d = timings[task_symbol[asyncio.current_task()]]
        d['A1_espera_inicio'] = time.perf_counter_ns()
        if mode == 'jump10':
            # Offline-only control: traverse the same explicitly simulated
            # interval in capped increments, without touching the runner.
            while fases.utc() < target:
                await fases.sleep(min(.010, max(.001, target-fases.utc())))
        else:
            await a1_wait(fases,target)
        d['A1_espera_fim'] = time.perf_counter_ns()

    accepted_by_req = {}
    reserve = fixture.runner.reservar_em_fases
    b_start = BordaFases.b_inicio
    wire_write = fixture.dry.Wire.write

    def on_decision(*args, **kw):
        t = time.perf_counter_ns()
        ret = persist(*args, **kw)
        sym = kw['symbol']
        task_symbol[asyncio.current_task()] = sym
        timings[sym] = {'dec': t, 'dec_persistida': time.perf_counter_ns(), 'sinal_pronto': signal_ready[sym]}
        return ret

    async def on_reserve(fases, idx, **kw):
        sym = task_symbol[asyncio.current_task()]
        d = timings[sym]
        d['reserva_entrou'] = time.perf_counter_ns()
        d['fake_reserva_entrou'] = fases.utc()
        ret = await reserve(fases, idx, **kw)
        d['reserva_saiu'] = time.perf_counter_ns()
        d['fake_reserva_saiu'] = fases.utc()
        return ret

    async def on_b_start(fases, idx):
        sym = task_symbol[asyncio.current_task()]
        d = timings[sym]
        d['B_entrou'] = time.perf_counter_ns()
        d['fake_B_entrou'] = fases.utc()
        result = await b_start(fases, idx)
        d['B_saiu'] = time.perf_counter_ns()
        d['fake_B_saiu'] = fases.utc()
        return result

    def on_write(wire, bytes_to_send):
        t = time.perf_counter_ns()
        wire_write(wire, bytes_to_send)
        parser = parsers.get(wire)
        if parser is None:
            parsers[wire] = parser = ServerProtocol(state=OPEN)
        parser.receive_data(bytes_to_send)
        for event in parser.events_received():
            if not isinstance(event.data, (str, bytes)):
                continue
            try:
                request = json.loads(event.data)
            except ValueError:
                continue
            if 'buy' in request:
                sym = request['buy'].removeprefix('p-')
                d = timings[sym]
                keys = ('dec', 'dec_persistida', 'reserva_entrou', 'reserva_saiu', 'B_entrou', 'B_saiu', 'sinal_pronto', 'proposta_inicio', 'proposta_fim', 'risco_inicio', 'risco_fim', 'A1_espera_inicio', 'A1_espera_fim')
                elapsed = {k: (d[k] - d['dec']) / 1e6 for k in keys}
                sent_by_req[request['req_id']] = t
                rows.append(dict(episode=episode, symbol=sym, req_id=request['req_id'],
                                 ate_envio_ms=(t - d['dec']) / 1e6,
                                 marcos_ms=elapsed,
                                 marcos_fake_s={k: v-fixture.E for k, v in d.items() if k.startswith('fake_')}))

    async def with_broker_marks(*args, **kwargs):
        assert kwargs.get('on_buy') is None
        def consume(req):
            queued_by_req[req['req_id']] = time.perf_counter_ns()
        kwargs['on_buy'] = consume
        return await run_multi(*args, **kwargs)

    def fake_reply(server, data, *args, **kwargs):
        t = time.perf_counter_ns()
        if b'"msg_type": "buy"' in data:
            body = json.loads(data)
            responses[body['req_id']] = t
        return server_send(server, data, *args, **kwargs)

    assert inspect.iscoroutinefunction(reserve)
    assert mode in {'normal', 'jump10'}
    monkeypatch.setattr(fixture.runner, 'executar_borda_async', on_plan)
    monkeypatch.setattr(fixture.runner, 'prepare_quote_multi', on_quote)
    monkeypatch.setattr(RiskManager, 'reserve_forex_intent', on_risk)
    monkeypatch.setattr(BordaFases, '_espera_relogio', on_clock)
    monkeypatch.setattr(DemoReadOnlySession, '_await_incoming_message', on_ack)
    monkeypatch.setattr(fixture, '_run_multi' , with_broker_marks)
    monkeypatch.setattr(ServerProtocol, 'send_text', fake_reply)
    monkeypatch.setattr(fixture.runner, '_persist_decision', on_decision)
    monkeypatch.setattr(fixture.runner, 'reservar_em_fases', on_reserve)
    monkeypatch.setattr(BordaFases, 'b_inicio', on_b_start)
    monkeypatch.setattr(fixture.dry.Wire, 'write', on_write)
    await fixture.test_e2e_4_pares_pernas_disjuntas_3_compras_e_teto(tmp_path, monkeypatch, capsys)
    assert len(rows) == 3
    for row in rows:
        rid = row.pop('req_id')
        sent, consumed, reply = sent_by_req[rid], queued_by_req[rid], responses[rid]
        accepted = accepted_by_req[rid]
        assert sent <= consumed <= reply <= accepted
        row['decisao_ate_ack_ms'] = row['ate_envio_ms'] + (accepted-sent)/1e6
        row['envio_ate_ack_ms'] = (accepted-sent)/1e6
        row['marcos_transporte_mono_ns'] = dict(envio=sent, consumo_da_fila=consumed, resposta=reply)
        row['transporte_ms'] = dict(fila=(consumed-sent)/1e6, prepara_resposta=(reply-consumed)/1e6)
    log = [json.loads(line) for line in
           (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()]
    recusas_atraso = [r.get('gate_reason', '') for r in log if any(
        k in str(r.get('gate_reason', '')).casefold() for k in
        ('tardio', 'atraso', 'sem_margem_envio', 'corte_dispatch'))]
    for row in rows:
        row['recusas_atraso_no_episodio'] = recusas_atraso
    dest = Path(os.environ['ODT_TRACE_DIR']) / f'episode-{episode:02}.json'
    dest.write_text(json.dumps(rows) + '\n')
