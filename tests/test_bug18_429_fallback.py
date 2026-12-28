"""Bug 18: 429 com rota seguinte troca de provedor sem retry na cota
estourada, e provedor em falha recente e pulado pelos agentes
seguintes enquanto houver alternativa (sem stampede)."""
import asyncio

import scripts.aceite_1_live_demo as runner


class _E429(Exception):
    def __init__(self):
        self.response = type('R', (), dict(status_code=429,
                                           headers={}))()


class _Cli429:
    def __init__(self):
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        raise _E429()


class _CliOk:
    def __init__(self):
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        return 'ok'


async def _nosleep(_s):
    return None


def _fc(clientes, provedores):
    fc = runner._FailoverLlmClient(
        clientes, ['m1'], provider='t',
        models_per_client=[['m1']] * len(clientes),
        sleep=_nosleep, cooldown_429_s=(60.0, 75.0))
    fc.route_providers = list(provedores)
    return fc


def test_429_com_rota_seguinte_nao_retenta_e_troca():
    groq, reserva = _Cli429(), _CliOk()
    fc = _fc([groq, reserva], ['groq', 'gemini'])
    assert asyncio.run(fc.complete('s', 'u', 'm')) == 'ok'
    assert groq.calls == 1  # sem os 2 retries na cota estourada
    assert reserva.calls == 1
    assert (0, 'm1') in fc._exhausted and fc.cooldowns_429 == 1


def test_agente_seguinte_pula_provedor_em_falha():
    groq, reserva = _Cli429(), _CliOk()
    fc = _fc([groq, reserva], ['groq', 'gemini'])
    assert asyncio.run(fc.complete('s', 'u', 'm')) == 'ok'
    # proxima chamada (outro agente): groq em falha/cooldown, vai
    # direto na reserva sem gastar chamada na cota estourada
    assert asyncio.run(fc.complete('s', 'u', 'm')) == 'ok'
    assert groq.calls == 1
    assert reserva.calls == 2


def test_429_ultima_rota_mantem_retry():
    groq = _Cli429()
    fc = _fc([groq], ['groq'])
    try:
        asyncio.run(fc.complete('s', 'u', 'm'))
        raise AssertionError('devia esgotar')
    except Exception as exc:
        assert type(exc).__name__ == 'ModelUnavailable'
    assert groq.calls == 3  # 1 + 2 retries: ultimo recurso
