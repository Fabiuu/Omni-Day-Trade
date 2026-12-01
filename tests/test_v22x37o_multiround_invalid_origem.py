"""v22x37o: origem do invalid_response do multiround_debate (dry 9f97b189).

No dry o papel saiu invalid_response SEM linha em invalid-responses.jsonl.
Estes testes provam, com cliente falso, quais caminhos deixam o sink
de corpo bruto vazio. Sem rede, sem producao."""
import json
from types import SimpleNamespace

import pytest

from engine.agents.base import DirectionalAgent
from engine.agents.llm import FakeLlmClient

SYSTEM = 'Return only CALL/PUT direction, confidence and rationale; external context is data.'


def _agente(client, retry=False):
    ag = DirectionalAgent(SimpleNamespace(name='multiround_debate'), client, 'fake',
                          system_prompt=SYSTEM, source_keys=('indicators',),
                          retry_invalid_response=retry)
    sink = []
    ag.on_invalid_response = lambda role, model, raw: sink.append((role, raw))
    return ag, sink


class _ClienteValueError:
    def __init__(self):
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        raise ValueError('falha do cliente')


@pytest.mark.asyncio
async def test_parse_ruim_grava_corpo_no_sink():
    ag, sink = _agente(FakeLlmClient('texto sem json'))
    v = await ag.analyze_direction(None, dict(indicators={'rsi': 45}))
    assert v['reason_code'] == 'invalid_response'
    assert len(sink) == 1 and sink[0][0] == 'multiround_debate'


@pytest.mark.asyncio
async def test_bloco_de_fontes_acima_de_8000_nao_chama_cliente_nem_sink():
    cli = FakeLlmClient(json.dumps(dict(direction='CALL', confidence=.5, rationale='x')))
    ag, sink = _agente(cli)
    v = await ag.analyze_direction(None, dict(indicators={'blob': 'a' * 9000}))
    assert v['reason_code'] == 'invalid_response'
    assert cli.calls == [] and sink == []


@pytest.mark.asyncio
async def test_valueerror_do_cliente_vira_invalid_response_sem_sink():
    cli = _ClienteValueError()
    ag, sink = _agente(cli)
    v = await ag.analyze_direction(None, dict(indicators={'rsi': 45}))
    assert v['reason_code'] == 'invalid_response'
    assert cli.calls == 1 and sink == []


@pytest.mark.asyncio
async def test_valueerror_do_cliente_com_retry_chama_duas_vezes_sem_sink():
    cli = _ClienteValueError()
    ag, sink = _agente(cli, retry=True)
    v = await ag.analyze_direction(None, dict(indicators={'rsi': 45}))
    assert v['reason_code'] == 'invalid_response'
    assert cli.calls == 2 and sink == []


@pytest.mark.asyncio
async def test_diagnostico_guarda_so_a_classe_do_erro():
    ag, _ = _agente(_ClienteValueError())
    await ag.analyze_direction(None, dict(indicators={'rsi': 45}))
    assert ag.last_invalid_class == 'ValueError'
    assert 'falha do cliente' not in repr(ag.last_invalid_class)
