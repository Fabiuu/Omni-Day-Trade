"""Item A (decisão registrada): calendario FF aquecido antes da 1a borda e
pares concorrentes esperam o fetch em voo (teto de tempo), sem None."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from engine.data.ff_calendar import FFCalendarRuntime
from engine.data.forex_context_role_provider import (
    collect_context_role_inputs)
from scripts.aceite_1_live_demo import _aquece_calendario

NOW = 1795740000.0  # sexta, mesma semana dos eventos
EV = json.dumps([dict(title='CPI', country='USD',
                      date='2026-11-27T07:00:00.000-05:00', impact='High',
                      forecast='2', previous='1')])


class Client:
    def __init__(self):
        self.calls, self.release, self.error = [], None, None

    async def get(self, url):
        self.calls.append(url)
        if self.release is not None:
            await self.release.wait()
        if self.error:
            raise self.error
        return SimpleNamespace(text=EV, raise_for_status=lambda: None)


def mk(timeout=5):
    h = Client()
    r = FFCalendarRuntime(h, ttl_s=3600, timeout_s=timeout,
                          clock=lambda: 0.0 + len(h.calls) * 0.0,
                          utc_clock=lambda: NOW)
    return r, h


@pytest.mark.asyncio
async def test_concorrentes_esperam_o_fetch_em_voo():
    r, h = mk()
    h.release = asyncio.Event()
    t1 = asyncio.create_task(r.refresh_wait(5))
    await asyncio.sleep(0)
    t2 = asyncio.create_task(r.refresh_wait(5))
    t3 = asyncio.create_task(r.refresh_wait(5))
    await asyncio.sleep(0.1)
    assert not t2.done() and not t3.done()
    h.release.set()
    await asyncio.gather(t1, t2, t3)
    assert len(h.calls) == 1
    assert r.get() and r.get()[0]['source'] == 'forex_factory'


@pytest.mark.asyncio
async def test_espera_tem_teto_e_nao_trava():
    r, h = mk(timeout=30)
    h.release = asyncio.Event()
    t1 = asyncio.create_task(r.refresh_wait(5))
    await asyncio.sleep(0)
    res = await asyncio.wait_for(r.refresh_wait(0.2), timeout=3)
    assert res is None
    assert len(h.calls) == 1
    t1.cancel()
    try:
        await t1
    except BaseException:
        pass


@pytest.mark.asyncio
async def test_refresh_legado_continua_none_se_busy():
    r, h = mk(timeout=30)
    h.release = asyncio.Event()
    t1 = asyncio.create_task(r.refresh())
    await asyncio.sleep(0)
    assert await r.refresh() is None
    t1.cancel()
    try:
        await t1
    except BaseException:
        pass


@pytest.mark.asyncio
async def test_provider_pares_em_paralelo_todos_com_eventos():
    r, h = mk()
    h.release = asyncio.Event()

    async def um(sym):
        return await collect_context_role_inputs(
            sym, calendar_runtime=r, broker_status=lambda s: True,
            usd_context_provider=lambda: None, max_age_s=60)
    tasks = [asyncio.create_task(um(s)) for s in
             ('frxAUDCAD', 'frxAUDCHF', 'frxEURUSD')]
    await asyncio.sleep(0.1)
    h.release.set()
    outs = await asyncio.gather(*tasks)
    assert all(isinstance(o['events'], list) and o['events'] for o in outs)
    assert len(h.calls) == 1


@pytest.mark.asyncio
async def test_warmup_ok_nao_loga_e_falha_loga_unknown(capsys):
    r, h = mk()
    logs = []
    out = await _aquece_calendario(r, log_cycle=lambda **k: logs.append(k))
    assert out['calendar_warmup'] == 'ok' and logs == []
    assert '"calendar_warmup": "ok"' in capsys.readouterr().out
    r2, h2 = mk()
    h2.error = RuntimeError('x')
    logs2 = []
    out2 = await _aquece_calendario(r2, log_cycle=lambda **k: logs2.append(k))
    assert out2['calendar_warmup'] == 'calendar_unknown'
    assert logs2 and logs2[0]['gate_reason'] == 'calendar_unknown_warmup'


@pytest.mark.asyncio
async def test_warmup_ignora_calendario_que_nao_e_o_real():
    assert await _aquece_calendario(object()) is None
