"""Diagnóstico por etapa, sem alterar o código versionado ou os relógios."""
import asyncio
import functools
import json
import os
from pathlib import Path
import time

import pytest

from engine.application import forex_demo_reservation as reservation
from engine.application.borda_fases import BordaFases
from engine.data.deriv_demo_readonly import DemoReadOnlySession
from tests import test_item8_e2e_pesado as fixture


@pytest.mark.asyncio
async def test_diagnostica_a0a1(tmp_path, monkeypatch, capsys):
    spans = []
    active = {}
    orig = fixture.runner.reservar_em_fases

    def mark(name, start, extra=None):
        episode = active.get(asyncio.current_task())
        if episode is not None:
            spans.append(dict(etapa=name, ordem=episode, inicio_mono_ns=start,
                              ms=(time.monotonic_ns()-start)/1e6, extra=extra))

    def sync(fn, name):
        @functools.wraps(fn)
        def call(*a, **k):
            t = time.monotonic_ns()
            try:
                return fn(*a, **k)
            finally:
                mark(name,t)
        return call

    def async_wrap(fn, name):
        @functools.wraps(fn)
        async def call(*a, **k):
            t = time.monotonic_ns()
            try:
                return await fn(*a, **k)
            finally:
                mark(name,t)
        return call

    async def stages(fases, idx, *, quote, gate, exposicao, reserva):
        task = asyncio.current_task()
        active[task] = idx
        t = time.monotonic_ns()
        try:
            return await orig(fases, idx, quote=async_wrap(quote,'A0_cotacao'),
                              gate=sync(gate,'A1_gate'), exposicao=sync(exposicao,'A1_exposicao_estado'),
                              reserva=sync(reserva,'A1_reserva_local'))
        finally:
            mark('A0_A1_total',t)
            active.pop(task)

    original_json = json.dumps
    def dump(obj, *a, **kw):
        if asyncio.current_task() not in active:
            return original_json(obj, *a, **kw)
        t = time.monotonic_ns()
        try:
            return original_json(obj, *a, **kw)
        finally:
            mark('json_dumps_ativo',t)

    session_init = DemoReadOnlySession.__init__
    def init(obj,*a,**kw):
        session_init(obj,*a,**kw)
        for name in ('tx','lock'):
            instance=getattr(obj, '_DemoReadOnlySession__'+name)
            setattr(instance,'acquire',async_wrap(instance.acquire,'espera_lock_'+name))

    def logged_open(*a, **kw):
        file = open(*a, **kw)
        if Path(a[0]).name != 'cycle-log.jsonl':
            return file
        class TimedFile:
            def __getattr__(self, k): return getattr(file,k)
            def write(self, data):
                t=time.monotonic_ns()
                try: return file.write(data)
                finally: mark('log_write_ativo', t)
            def flush(self):
                t=time.monotonic_ns()
                try: return file.flush()
                finally: mark('log_flush_ativo', t)
        return TimedFile()

    # json.dumps patched only while in this loop. Skip other asyncio users.
    dump_orig = dump
    def safe_dump(*args, **kwargs):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return original_json(*args, **kwargs)
        return dump_orig(*args, **kwargs)

    monkeypatch.setattr(fixture.runner,'reservar_em_fases',stages)
    monkeypatch.setattr(fixture.runner,'open',logged_open,raising=False)
    monkeypatch.setattr(json,'dumps',safe_dump)
    monkeypatch.setattr(reservation,'_bind_multi',sync(reservation._bind_multi,'bind_leitura_estado'))
    monkeypatch.setattr(BordaFases,'_espera_relogio',async_wrap(BordaFases._espera_relogio,'espera_relogio_fake'))
    monkeypatch.setattr(BordaFases,'_espera_turno',async_wrap(BordaFases._espera_turno,'espera_turno'))
    monkeypatch.setattr(DemoReadOnlySession,'__init__',init)
    key='_DemoReadOnlySession__request'
    monkeypatch.setattr(DemoReadOnlySession,key,async_wrap(getattr(DemoReadOnlySession,key),'IO_websocket_simulado'))
    await fixture.test_e2e_4_pares_pernas_disjuntas_3_compras_e_teto(tmp_path,monkeypatch,capsys)
    assert len([s for s in spans if s['etapa']=='A0_A1_total']) == 3
    Path(os.environ['ODT_A0A1_OUT']).write_text(original_json(spans)+'\n')
