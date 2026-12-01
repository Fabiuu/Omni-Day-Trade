"""pacote5: limite estrito da rationale parametrizado (engine 500, runner 1000)."""
import asyncio
import inspect
import json
import pathlib

import pytest

from engine.agents.base import DirectionalAgent
from engine.agents.knowledge import compose_directional_system
from engine.agents.llm import (parse_directional_json,
                               parse_directional_json_tolerant)


def _voto(n):
    return json.dumps(dict(direction='CALL', confidence=0.5,
                           rationale='x' * n))


def test_default_engine_segue_500():
    assert parse_directional_json(_voto(500))['rationale'] == 'x' * 500
    with pytest.raises(ValueError):
        parse_directional_json(_voto(501))


def test_limite_1000_aceita_sem_truncar():
    r = parse_directional_json(_voto(900), rationale_max=1000)
    assert len(r['rationale']) == 900 and '_rationale_truncada_de' not in r
    with pytest.raises(ValueError):
        parse_directional_json(_voto(1001), rationale_max=1000)


def test_tolerante_corta_so_acima_do_limite():
    r = parse_directional_json_tolerant(_voto(900), rationale_max=1000)
    assert len(r['rationale']) == 900 and '_rationale_truncada_de' not in r
    r = parse_directional_json_tolerant(_voto(1200), rationale_max=1000)
    assert len(r['rationale']) == 1000 and r['_rationale_truncada_de'] == 1200


class _Inner:
    name = 'favor'

    async def analyze(self, c, ctx):
        return None


class _Cli:
    def __init__(self, resp):
        self.resp = resp

    async def complete(self, system, user, model):
        return self.resp


def _agente(resp, **kw):
    return DirectionalAgent(_Inner(), _Cli(resp), 'm', system_prompt='s',
                            source_keys=('indicators',), **kw)


def test_agente_default_rejeita_900_e_1000_aceita():
    ctx = {'indicators': {'a': 1}, 'symbol': 'E'}
    r = asyncio.run(_agente(_voto(900)).analyze_direction('c', ctx))
    assert r['reason_code'] == 'invalid_response'
    r = asyncio.run(_agente(_voto(900), rationale_max=1000)
                    .analyze_direction('c', ctx))
    assert r['status'] == 'available' and len(r['rationale']) == 900


def test_rationale_max_fora_da_faixa_recusado():
    for v in (499, 1001, True, '800'):
        with pytest.raises(ValueError):
            _agente(_voto(10), rationale_max=v)


def test_prompt_segue_pedindo_450_e_runner_passa_1000():
    assert '450' in compose_directional_system('favor')
    fonte = pathlib.Path('scripts/aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert 'rationale_max=1000,' in fonte
    assert 'rationale_max' in inspect.signature(
        __import__('engine.agents.team', fromlist=['x']).build_team).parameters
