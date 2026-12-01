"""Item B (decisão registrada): fallback por fila esgotada espera ate E-8
antes de ancorar no candle atual (dry 4 borda 21:45: ancora E-84 expirou)."""
import asyncio

import pytest

from scripts.aceite_1_live_demo import _espera_reancora_fallback

E = 1800.0  # borda em minuto cheio (E % 60 == 0)


class Rel:
    def __init__(self, t):
        self.t = t
        self.sleeps = []

    def utc(self):
        return self.t

    async def sleep(self, d):
        self.sleeps.append(d)
        self.t += d


@pytest.mark.asyncio
async def test_espera_ate_e_menos_8_e_loga_uma_vez():
    r = Rel(E - 84)
    logs = []
    w = await _espera_reancora_fallback(
        E, r.utc, r.sleep, lambda: False, lambda: logs.append(1))
    assert abs(r.t - (E - 8)) < 1e-6
    assert abs(w - 76) < 1e-6
    assert logs == [1]
    assert max(r.sleeps) <= 1.0


@pytest.mark.asyncio
async def test_sem_espera_quando_ja_passou_do_e8():
    r = Rel(E - 5)
    logs = []
    w = await _espera_reancora_fallback(
        E, r.utc, r.sleep, lambda: False, lambda: logs.append(1))
    assert w == 0.0 and r.sleeps == [] and logs == []


@pytest.mark.asyncio
async def test_stop_interrompe_a_espera():
    r = Rel(E - 84)
    n = {'i': 0}

    def parou():
        n['i'] += 1
        return n['i'] > 3
    await _espera_reancora_fallback(E, r.utc, r.sleep, parou)
    assert len(r.sleeps) == 3


@pytest.mark.asyncio
async def test_clock_que_nao_avanca_nao_gira_sem_fim():
    class Fixo(Rel):
        async def sleep(self, d):
            self.sleeps.append(d)
    r = Fixo(E - 84)
    await asyncio.wait_for(
        _espera_reancora_fallback(E, r.utc, r.sleep, lambda: False), 2)
    assert len(r.sleeps) <= 84 + 3


@pytest.mark.asyncio
async def test_relogio_com_erro_nao_levanta():
    def ruim():
        raise RuntimeError('x')
    r = Rel(0)
    assert await _espera_reancora_fallback(
        E, ruim, r.sleep, lambda: False) == 0.0


@pytest.mark.asyncio
async def test_sem_virada_de_candle_antes_do_despacho_nao_espera():
    # E-30: proximo close M1 e a propria borda (> E-2): fallback imediato.
    r = Rel(E - 30)
    logs = []
    w = await _espera_reancora_fallback(
        E, r.utc, r.sleep, lambda: False, lambda: logs.append(1))
    assert w == 0.0 and r.sleeps == [] and logs == []


@pytest.mark.asyncio
async def test_com_virada_entre_agora_e_despacho_espera():
    # E-84: close em E-60 cai antes do despacho -> espera ate E-8.
    r = Rel(E - 84)
    w = await _espera_reancora_fallback(E, r.utc, r.sleep, lambda: False)
    assert abs(r.t - (E - 8)) < 1e-6 and w > 70
