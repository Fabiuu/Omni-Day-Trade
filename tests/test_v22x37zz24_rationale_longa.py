"""v22x37zz24 (decisão registrada): rationale longa e truncada em 500 no caminho
tolerante (producao), com o voto valendo e o tamanho original marcado. O
parser estrito segue rejeitando (contrato antigo intacto)."""
import json

import pytest

from engine.agents.llm import (parse_directional_json,
                               parse_directional_json_tolerant)
import asyncio

from engine.agents.base import DirectionalAgent
from engine.agents.knowledge import compose_directional_system


def _voto(n, d='PUT', c=0.45):
    return json.dumps(dict(direction=d, confidence=c, rationale='a' * n))


@pytest.mark.parametrize('n', [559, 749, 518])
def test_tolerante_trunca_e_voto_vale(n):
    r = parse_directional_json_tolerant(_voto(n))
    assert r['direction'] == 'PUT' and r['confidence'] == 0.45
    assert len(r['rationale']) == 500 and r['_rationale_truncada_de'] == n


def test_ate_500_nao_marca_truncamento():
    r = parse_directional_json_tolerant(_voto(500))
    assert '_rationale_truncada_de' not in r and len(r['rationale']) == 500


def test_estrito_continua_rejeitando():
    with pytest.raises(ValueError):
        parse_directional_json(_voto(501))


def test_tolerante_continua_rejeitando_vazia_e_direcao_invalida():
    with pytest.raises(ValueError):
        parse_directional_json_tolerant(_voto(0))
    with pytest.raises(ValueError):
        parse_directional_json_tolerant(_voto(600, d='WAIT'))


class _Client:
    def __init__(self, resp):
        self.resp = resp

    async def complete(self, system, user, model):
        return self.resp


class _Inner:
    name = 'contra'

    async def analyze(self, candidate, context):
        return {}


def _analisa(resp, tolerante):
    ag = DirectionalAgent(_Inner(), _Client(resp), 'm', system_prompt='x',
                          source_keys=('fechamentos',), tolerant_parse=tolerante)
    r = asyncio.run(ag.analyze_direction(
        'c', {'fechamentos': [1.1, 1.2], 'symbol': 'EURUSD'}))
    return ag, r


@pytest.mark.parametrize('n', [559, 749, 518])
def test_agente_tolerante_voto_disponivel_com_marca(n):
    ag, r = _analisa(_voto(n), True)
    assert r['status'] == 'available' and r['direction'] == 'PUT'
    assert len(r['rationale']) == 500 and '_rationale_truncada_de' not in r
    assert ag.last_rationale_truncada_de == n


def test_agente_estrito_segue_invalid_response():
    ag, r = _analisa(_voto(559), False)
    assert r['reason_code'] == 'invalid_response'


def test_marca_zera_no_voto_seguinte():
    ag, _ = _analisa(_voto(559), True)
    ag.client.resp = _voto(100)
    asyncio.run(ag.analyze_direction('c', {'fechamentos': [1], 'symbol': 'E'}))
    assert ag.last_rationale_truncada_de is None


def test_prompt_pede_450():
    t = compose_directional_system('favor')
    assert '450' in t and 'até 500' not in t
