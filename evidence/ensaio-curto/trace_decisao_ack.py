"""Instrumentação offline do runner e transporte fake."""
import asyncio
import inspect
import json
import os
import time
from pathlib import Path

import pytest
from websockets.protocol import Protocol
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
            d = timings[task_symbol[asyncio.current_task()]]
            t = time.perf_counter_ns()
            await a1_wait(fases,target)
            span(d,'espera_agenda_A0',t,time.perf_counter_ns())
            return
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
        span(d,'espera_agenda_A1',d['A1_espera_inicio'],d['A1_espera_fim'])

    accepted_by_req = {}
    original_dump = json.dumps
    original_request = DemoReadOnlySession._DemoReadOnlySession__request
    original_send = Protocol.send_text
    original_run = fixture.runner.run
    proposal_entry = {}

    def current():
        try:
            return timings.get(task_symbol.get(asyncio.current_task()))
        except RuntimeError:
            return None

    def span(d, name, t0, t1):
        d.setdefault('subspans', {}).setdefault(name, []).append((t0,t1))

    async def request(session, payload, kind):
        d = current()
        if d is not None and kind == 'proposal':
            task = asyncio.current_task()
            proposal_entry[task] = time.perf_counter_ns()
            try:
                return await original_request(session,payload,kind)
            finally:
                proposal_entry.pop(task,None)
        return await original_request(session,payload,kind)

    def dumps(obj, *a, **kw):
        d = current()
        if d is None or not isinstance(obj,dict) or not ('proposal' in obj or 'buy' in obj):
            return original_dump(obj,*a,**kw)
        t = time.perf_counter_ns()
        result = original_dump(obj,*a,**kw)
        t1 = time.perf_counter_ns()
        if obj.get('proposal') == 1:
            start = proposal_entry.get(asyncio.current_task())
            if start is not None:
                span(d,'proposta_montagem_pre_serializacao',start,t)
                span(d,'proposta_serializacao',t,t1)
        elif 'buy' in obj and 'req_id' in obj:
            span(d,'buy_serializacao',t,t1)
        return result

    def ws_send(protocol, payload, *a, **kw):
        d = current()
        if d is not None and isinstance(payload,bytes) and b'"buy":' in payload:
            d['buy_ws_send_inicio'] = time.perf_counter_ns()
        return original_send(protocol,payload,*a,**kw)

    def traced_open(*a, **kw):
        f = open(*a,**kw)
        if Path(a[0]).name != 'cycle-log.jsonl':
            return f
        class Logged:
            def __getattr__(self, k):
                return getattr(f,k)
            def write(self,text):
                d = current()
                t = time.perf_counter_ns()
                result = f.write(text)
                if d is not None:
                    span(d,'log_write',t,time.perf_counter_ns())
                return result
            def flush(self):
                d = current()
                t = time.perf_counter_ns()
                result = f.flush()
                if d is not None:
                    span(d,'log_flush',t,time.perf_counter_ns())
                return result
        return Logged()

    async def traced_run(*a, **kw):
        sleep = kw['sleep']
        async def measured_sleep(delay):
            d = current()
            # Runner's 250 ms polling after reservation and before the B
            # barrier, in the only multi-contract fixture exercised here.
            track = (d is not None and delay == .25 and 'risco_fim' in d
                     and 'B_entrou' not in d)
            t = time.perf_counter_ns()
            await sleep(delay)
            if track:
                span(d,'espera_agenda_B',t,time.perf_counter_ns())
        kw['sleep'] = measured_sleep
        return await original_run(*a,**kw)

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
        t_end = time.perf_counter_ns()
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
                spans = d['subspans']
                def ms(name, floor=0):
                    return sum(max(0,min(e,t)-max(b,floor)) for b,e in spans.get(name,[]))/1e6
                agenda = sum(ms('espera_agenda_'+k) for k in ('A0','A1','B'))
                assert agenda <= (t-d['dec'])/1e6 and 'proposta_montagem_pre_serializacao' in spans
                details = {k:ms(k) for k in ('espera_agenda_A0','espera_agenda_A1','espera_agenda_B','proposta_montagem_pre_serializacao','proposta_serializacao','buy_serializacao')}
                details.update(espera_agenda_total=agenda,
                    decisao_ate_envio_menos_agenda=(t-d['dec'])/1e6-agenda,
                    log_write_pos_risco=ms('log_write',d['risco_fim']),
                    log_flush_pos_risco=ms('log_flush',d['risco_fim']),
                    ws_send_inicio_ate_escrita=(t-d['buy_ws_send_inicio'])/1e6,
                    escrita_transporte_fake=(t_end-t)/1e6)
                rows.append(dict(episode=episode, symbol=sym, req_id=request['req_id'],
                                 ate_envio_ms=(t - d['dec']) / 1e6,
                                 marcos_ms=elapsed, subetapas_ms=details,
                                 marcos_fake_s={k: v-fixture.E for k, v in d.items() if k.startswith('fake_')}))

    class HybridClock(dict):
        """Real monotonic progression only around the order edge."""
        crossing = None
        finished = False

        def __getitem__(self, key):
            if key == 't' and self.crossing is not None and not self.finished:
                now = fixture.E - 3.6 + (time.perf_counter() - self.crossing)
                if now >= fixture.E + .9:
                    self.finished = True
                    super().__setitem__('t', now)
                return now
            return super().__getitem__(key)

        def __setitem__(self,key,value):
            if key != 't' or self.finished:
                return super().__setitem__(key,value)
            if self.crossing is None and value >= fixture.E - 3.6:
                self.crossing = time.perf_counter()
            if self.crossing is None:
                return super().__setitem__(key,value)

        def in_real_window(self):
            self['t']
            return self.crossing is not None and not self.finished

    def hybrid_fixture():
        source = inspect.getsource(run_multi)
        a = "clock = {'t': clock_start}"
        b = 'async def fake_sleep(d):'
        c = 'async def fake_sleep_e8(d):'
        assert all(source.count(x) == 1 for x in (a,b,c))
        source = source.replace(a, "clock = HybridClock(t=clock_start)")
        source = source.replace(b,b+"\n        if clock.in_real_window():\n            await asyncio.sleep(min(.010, max(d,.001)))\n            _aplicar_instantes()\n            return")
        source = source.replace(c,c+"\n        if clock.in_real_window():\n            await fake_sleep(d)\n            return")
        scope = dict(run_multi.__globals__,HybridClock=HybridClock)
        exec(compile(source,'<fixture-janela-real>','exec'),scope)
        return scope['_run_multi']

    async def with_broker_marks(*args, **kwargs):
        assert kwargs.get('on_buy') is None
        def consume(req):
            queued_by_req[req['req_id']] = time.perf_counter_ns()
        kwargs['on_buy'] = consume
        return await (hybrid_fixture() if mode == 'real-edge' else run_multi)(*args, **kwargs)

    def fake_reply(server, data, *args, **kwargs):
        t = time.perf_counter_ns()
        if b'"msg_type": "buy"' in data:
            body = json.loads(data)
            responses[body['req_id']] = t
        return server_send(server, data, *args, **kwargs)

    assert inspect.iscoroutinefunction(reserve)
    assert mode in {'normal', 'jump10', 'real-edge'}
    monkeypatch.setattr(json,'dumps',dumps)
    monkeypatch.setattr(DemoReadOnlySession,'_DemoReadOnlySession__request',request)
    monkeypatch.setattr(Protocol,'send_text',ws_send)
    monkeypatch.setattr(fixture.runner,'open',traced_open,raising=False)
    monkeypatch.setattr(fixture.runner,'run',traced_run)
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
