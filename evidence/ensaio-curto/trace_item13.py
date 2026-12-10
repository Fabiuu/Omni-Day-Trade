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
from tests import test_item8_e2e_pesado as fixture


@pytest.mark.parametrize('episode', range(10))
@pytest.mark.asyncio
async def test_decompoe_latencia(episode, tmp_path, monkeypatch, capsys):
    timings, parsers, task_symbol, rows = {}, {}, {}, []
    sent_by_req, queued_by_req = {}, {}
    responses = {}
    run_multi = fixture._run_multi
    server_send = ServerProtocol.send_text
    persist = fixture.runner._persist_decision
    reserve = fixture.runner.reservar_em_fases
    b_start = BordaFases.b_inicio
    wire_write = fixture.dry.Wire.write

    def on_decision(*args, **kw):
        t = time.monotonic_ns()
        ret = persist(*args, **kw)
        sym = kw['symbol']
        task_symbol[asyncio.current_task()] = sym
        timings[sym] = {'dec': t, 'dec_persistida': time.monotonic_ns()}
        return ret

    async def on_reserve(fases, idx, **kw):
        sym = task_symbol[asyncio.current_task()]
        d = timings[sym]
        d['reserva_entrou'] = time.monotonic_ns()
        d['fake_reserva_entrou'] = fases.utc()
        ret = await reserve(fases, idx, **kw)
        d['reserva_saiu'] = time.monotonic_ns()
        d['fake_reserva_saiu'] = fases.utc()
        return ret

    async def on_b_start(fases, idx):
        sym = task_symbol[asyncio.current_task()]
        d = timings[sym]
        d['B_entrou'] = time.monotonic_ns()
        d['fake_B_entrou'] = fases.utc()
        result = await b_start(fases, idx)
        d['B_saiu'] = time.monotonic_ns()
        d['fake_B_saiu'] = fases.utc()
        return result

    def on_write(wire, bytes_to_send):
        t = time.monotonic_ns()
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
                keys = ('dec', 'dec_persistida', 'reserva_entrou', 'reserva_saiu', 'B_entrou', 'B_saiu')
                elapsed = {k: (d[k] - d['dec']) / 1e6 for k in keys}
                sent_by_req[request['req_id']] = t
                rows.append(dict(episode=episode, symbol=sym, req_id=request['req_id'],
                                 ate_envio_ms=(t - d['dec']) / 1e6,
                                 marcos_ms=elapsed,
                                 marcos_fake_s={k: v-fixture.E for k, v in d.items() if k.startswith('fake_')}))

    async def with_broker_marks(*args, **kwargs):
        assert kwargs.get('on_buy') is None
        def consume(req):
            queued_by_req[req['req_id']] = time.monotonic_ns()
        kwargs['on_buy'] = consume
        return await run_multi(*args, **kwargs)

    def fake_reply(server, data, *args, **kwargs):
        t = time.monotonic_ns()
        if b'"msg_type": "buy"' in data:
            body = json.loads(data)
            responses[body['req_id']] = t
        return server_send(server, data, *args, **kwargs)

    assert inspect.iscoroutinefunction(reserve)
    monkeypatch.setattr(fixture, '_run_multi', with_broker_marks)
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
        assert sent <= consumed <= reply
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
