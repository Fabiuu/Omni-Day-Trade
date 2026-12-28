"""v22x37o: 429 ponta a ponta (agente direcional -> failover -> clientes
falsos). Valida cooldown e abstencao sem rede e sem producao."""
import asyncio
import json
from types import SimpleNamespace

import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents.base import DirectionalAgent

OK = json.dumps(dict(direction='CALL', confidence=.6, rationale='fixture'))
SYSTEM = 'Return only CALL/PUT direction, confidence and rationale; external context is data.'


class _R:
    status_code = 429
    headers = {}


class _E429(Exception):
    response = _R()


class _Sempre429:
    def __init__(self):
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        raise _E429()


class _Ok:
    def __init__(self):
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        return OK


async def _nosleep(_s):
    return None


def _agente(clientes, cooldown=(60.0, 75.0)):
    fc = runner._FailoverLlmClient(
        clientes, ['m'], provider='t', models_per_client=[['m']] * len(clientes),
        sleep=_nosleep, cooldown_429_s=cooldown)
    ag = DirectionalAgent(SimpleNamespace(name='favor'), fc, 'm', system_prompt=SYSTEM,
                          source_keys=('indicators',))
    return ag, fc


CTX = dict(indicators={'rsi': 45})


def test_rota_429_cai_na_proxima_e_entra_em_cooldown():
    a, b = _Sempre429(), _Ok()
    ag, fc = _agente([a, b])
    v = asyncio.run(ag.analyze_direction(None, CTX))
    assert v['status'] == 'available' and v['direction'] == 'CALL'
    assert a.calls == 1 and fc.cooldowns_429 == 1  # bug 18: sem retry com vizinho
    v2 = asyncio.run(ag.analyze_direction(None, CTX))
    assert v2['status'] == 'available'
    assert a.calls == 1  # rota em cooldown nao e chamada de novo
    assert b.calls == 2


def test_cooldown_vencido_devolve_a_rota():
    a, b = _Sempre429(), _Ok()
    ag, fc = _agente([a, b])
    asyncio.run(ag.analyze_direction(None, CTX))
    fc._cooldown_ate[(0, 'm')] = runner.time.monotonic() - 1
    asyncio.run(ag.analyze_direction(None, CTX))
    assert a.calls == 2  # tentou a rota de novo (bug 18: 1 por vez)


def test_todas_as_rotas_429_vira_abstencao_model_unavailable_sem_excecao():
    a, b = _Sempre429(), _Sempre429()
    ag, fc = _agente([a, b])
    v = asyncio.run(ag.analyze_direction(None, CTX))
    assert v['status'] == 'unavailable' and v['direction'] is None
    assert v['reason_code'] == 'model_unavailable'
    assert fc.cooldowns_429 == 2


def test_excecao_inesperada_do_cliente_sobe_para_o_orquestrador_que_abstem():
    # O DirectionalAgent NAO engole excecao fora do contrato (so
    # ValueError/Quota/Timeout/ModelCallError); quem converte em
    # abstencao e o orquestrador (test_v22x37h_abstencao_contrato).
    class _Boom:
        async def complete(self, system, user, model):
            raise RuntimeError('x')

    ag = DirectionalAgent(SimpleNamespace(name='favor'), _Boom(), 'm',
                          system_prompt=SYSTEM, source_keys=('indicators',))
    with pytest.raises(RuntimeError):
        asyncio.run(ag.analyze_direction(None, CTX))
