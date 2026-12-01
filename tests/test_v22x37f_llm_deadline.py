"""v22x37f P2: prazo de LLM pelo candle e sem retry 429 sem folga."""
import asyncio
import time

import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents.model_adapter import ModelUnavailable


class _Cli:
    def __init__(self, fn):
        self.fn = fn
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        return await self.fn(self.calls)


class _E429(Exception):
    def __init__(self):
        self.response = type('R', (), {'status_code': 429})()


def _fc(clients, modelos=None):
    modelos = modelos or [['m1'] for _ in clients]
    return runner._FailoverLlmClient(
        clients, [m for ms in modelos for m in ms], provider='t',
        models_per_client=modelos, sleep=_nosleep)


async def _nosleep(_s):
    return None


def test_sem_prazo_legado_intacto():
    async def ok(_n):
        return 'x'
    c = _Cli(ok)
    fc = _fc([c])
    assert asyncio.run(fc.complete('s', 'u', 'm')) == 'x'
    assert fc.deadline_cortes == 0


def test_prazo_estourado_levanta_model_unavailable_sem_chamar():
    async def ok(_n):
        return 'x'
    c = _Cli(ok)
    fc = _fc([c])
    fc.set_deadline(time.monotonic() + 0.2)
    with pytest.raises(ModelUnavailable):
        asyncio.run(fc.complete('s', 'u', 'm'))
    assert c.calls == 0 and fc.deadline_cortes == 1
    assert fc.calls_log[-1][4] == 'DeadlineCiclo'


def test_chamada_lenta_e_cortada_pelo_prazo():
    async def lento(_n):
        await asyncio.sleep(30)
    c = _Cli(lento)
    fc = _fc([c])
    fc.set_deadline(time.monotonic() + 1.3)
    t0 = time.monotonic()
    with pytest.raises(ModelUnavailable):
        asyncio.run(fc.complete('s', 'u', 'm'))
    assert time.monotonic() - t0 < 3.0
    assert c.calls == 1


def test_429_sem_folga_nao_retenta_nem_esgota_a_rota():
    async def r429(_n):
        raise _E429()
    c = _Cli(r429)
    fc = _fc([c])
    fc.set_deadline(time.monotonic() + 1.3)
    with pytest.raises(ModelUnavailable):
        asyncio.run(fc.complete('s', 'u', 'm'))
    assert c.calls == 1
    assert (0, 'm1') not in fc._exhausted


def test_429_com_folga_mantem_retry_legado():
    async def r429(_n):
        raise _E429()
    c = _Cli(r429)
    fc = _fc([c])
    with pytest.raises(ModelUnavailable):
        asyncio.run(fc.complete('s', 'u', 'm'))
    assert c.calls == 3 and (0, 'm1') in fc._exhausted


def test_prazo_velho_e_ignorado_e_limpo():
    async def ok(_n):
        return 'x'
    fc = _fc([_Cli(ok)])
    fc.set_deadline(time.monotonic() - 100)
    assert asyncio.run(fc.complete('s', 'u', 'm')) == 'x'
    assert fc._deadline_mono is None
    fc.set_deadline(None)
    assert fc._restante_s() is None
