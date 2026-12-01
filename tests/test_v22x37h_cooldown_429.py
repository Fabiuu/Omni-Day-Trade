"""v22x37h: cooldown de rota apos 429 esgotado, com Retry-After."""
import asyncio

import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents.model_adapter import ModelUnavailable


class _Resp:
    def __init__(self, ra=None):
        self.status_code = 429
        self.headers = {} if ra is None else {'retry-after': ra}


class _E429(Exception):
    def __init__(self, ra=None):
        self.response = _Resp(ra)


class _Cli:
    def __init__(self, falhas, ra=None):
        self.falhas = falhas
        self.ra = ra
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        if self.calls <= self.falhas:
            raise _E429(self.ra)
        return 'ok'


async def _nosleep(_s):
    return None


def _fc(cli, cooldown):
    return runner._FailoverLlmClient(
        [cli], ['m1'], provider='t', models_per_client=[['m1']],
        sleep=_nosleep, cooldown_429_s=cooldown)


def test_legado_sem_cooldown_rota_fica_esgotada():
    c = _Cli(99)
    fc = _fc(c, None)
    with pytest.raises(ModelUnavailable):
        asyncio.run(fc.complete('s', 'u', 'm'))
    assert (0, 'm1') in fc._exhausted and fc.cooldowns_429 == 0
    n = c.calls
    with pytest.raises(ModelUnavailable):
        asyncio.run(fc.complete('s', 'u', 'm'))
    assert c.calls == n  # nao chamou: esgotada para sempre


def test_cooldown_segura_e_depois_devolve_a_rota(monkeypatch):
    c = _Cli(3)  # 3 falhas = 1 + 2 retries; depois responde
    fc = _fc(c, (60.0, 75.0))
    with pytest.raises(ModelUnavailable):
        asyncio.run(fc.complete('s', 'u', 'm'))
    assert fc.cooldowns_429 == 1 and (0, 'm1') in fc._exhausted
    ate = fc._cooldown_ate[(0, 'm1')]
    agora = runner.time.monotonic()
    assert 59.0 <= ate - agora <= 75.5
    n = c.calls
    with pytest.raises(ModelUnavailable):  # ainda dentro do cooldown
        asyncio.run(fc.complete('s', 'u', 'm'))
    assert c.calls == n
    fc._cooldown_ate[(0, 'm1')] = agora - 1  # vence o cooldown
    assert asyncio.run(fc.complete('s', 'u', 'm')) == 'ok'
    assert (0, 'm1') not in fc._exhausted


def test_retry_after_maior_vale_com_teto_300():
    c = _Cli(99, ra='120')
    fc = _fc(c, (60.0, 75.0))
    with pytest.raises(ModelUnavailable):
        asyncio.run(fc.complete('s', 'u', 'm'))
    d = fc._cooldown_ate[(0, 'm1')] - runner.time.monotonic()
    assert 118.0 <= d <= 120.5
    c2 = _Cli(99, ra='9999')
    fc2 = _fc(c2, (60.0, 75.0))
    with pytest.raises(ModelUnavailable):
        asyncio.run(fc2.complete('s', 'u', 'm'))
    d2 = fc2._cooldown_ate[(0, 'm1')] - runner.time.monotonic()
    assert 298.0 <= d2 <= 300.5


def test_retry_after_invalido_ou_data_e_ignorado():
    assert runner._FailoverLlmClient._retry_after_s(_E429('abc')) is None
    assert runner._FailoverLlmClient._retry_after_s(
        _E429('Wed, 21 Oct 2026 07:28:00 GMT')) is None
    assert runner._FailoverLlmClient._retry_after_s(_E429('-5')) is None
    assert runner._FailoverLlmClient._retry_after_s(Exception()) is None


def test_401_nao_tem_cooldown():
    class _E401(Exception):
        def __init__(self):
            self.response = type('R', (), dict(status_code=401,
                                               headers={}))()

    class _C:
        calls = 0

        async def complete(self, s, u, m):
            _C.calls += 1
            raise _E401()
    fc = _fc(_C(), (60.0, 75.0))
    with pytest.raises(ModelUnavailable):
        asyncio.run(fc.complete('s', 'u', 'm'))
    assert (0, 'm1') in fc._exhausted and fc.cooldowns_429 == 0
    assert (0, 'm1') not in fc._cooldown_ate


def test_wiring_so_com_universo_forex_25():
    import pathlib
    src = pathlib.Path(runner.__file__).read_text(encoding='utf-8')
    assert 'cooldown_429_s=((60.0, 75.0) if getattr(' in src
