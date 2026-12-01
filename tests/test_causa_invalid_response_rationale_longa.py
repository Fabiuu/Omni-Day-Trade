"""Causa offline de invalid_response (synthesis/contra, e por tabela o
multiround, que chama esses agentes) nos soaks 62e8/395c: o corpo era um
JSON valido com as 3 chaves, rationale entre 518 e 749 chars, rejeitado
pelo limite estrito de 500. Comprimentos MEDIDOS no arquivo do Driver
(contagem so, sem texto). Prova da regra, nao do Windows."""
import json
import pytest
from engine.agents.llm import (parse_directional_json,
                               parse_directional_json_tolerant)

COMPRIMENTOS_MEDIDOS = [518, 524, 554, 559, 566, 608, 615, 663, 749]


def _corpo(n):
    return json.dumps({'direction': 'CALL', 'confidence': 0.45,
                       'rationale': 'x' * n})


@pytest.mark.parametrize('n', COMPRIMENTOS_MEDIDOS)
def test_reproduz_rejeicao_estrita_de_500(n):
    with pytest.raises(ValueError):
        parse_directional_json(_corpo(n))


@pytest.mark.parametrize('n', COMPRIMENTOS_MEDIDOS)
def test_config_do_runner_aceita(n):
    # runner: tolerante + rationale_max=1000 (pacote5), voto valido
    r = parse_directional_json_tolerant(_corpo(n), rationale_max=1000)
    assert r['direction'] == 'CALL' and len(r['rationale']) == n


@pytest.mark.parametrize('n', COMPRIMENTOS_MEDIDOS)
def test_tolerante_padrao_trunca_em_500(n):
    r = parse_directional_json_tolerant(_corpo(n))
    assert len(r['rationale']) == 500 and r['_rationale_truncada_de'] == n
