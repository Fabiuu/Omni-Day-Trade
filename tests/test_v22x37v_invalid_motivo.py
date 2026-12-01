"""v22x37v: motivo fixo da resposta invalida (so codigo, nunca texto)."""
import pytest

from engine.agents.llm import motivo_invalido, parse_directional_json


@pytest.mark.parametrize('resp,cod', [
    ('texto solto', 'json_invalido'),
    ('[1]', 'nao_objeto'),
    ('{"a":1}', 'chaves'),
    ('{"direction":"WAIT","confidence":0.5,"rationale":"x"}', 'direction'),
    ('{"direction":"CALL","confidence":"a","rationale":"x"}', 'confidence_tipo'),
    ('{"direction":"CALL","confidence":2,"rationale":"x"}', 'confidence_faixa'),
    ('{"direction":"CALL","confidence":0.5,"rationale":"' + 'x' * 600 + '"}',
     'rationale'),
    ('x' * 5000, 'resposta_grande'),
])
def test_motivo_por_causa(resp, cod):
    with pytest.raises(ValueError) as e:
        parse_directional_json(resp)
    assert motivo_invalido(e.value) == cod


def test_motivo_desconhecido_e_fechado():
    assert motivo_invalido(ValueError('segredo-abc')) == 'outro'
    assert motivo_invalido(ValueError()) == 'outro'
    assert motivo_invalido(ValueError('source bounds')) == 'fontes_grandes'


def test_motivo_vai_ao_artefato(tmp_path):
    import json
    from pathlib import Path
    import test_aceite1_live_dry_run as f

    class Ag:
        name = 'a'
        model = 'm'
        last_latency_s = 0.1
        last_invalid_class = 'ValueError'
        last_invalid_motivo = 'rationale'
    recs = dict(a=dict(action=None, confidence=None, status='unavailable',
                       reason_code='invalid_response'))
    f.runner._export_votes_jsonl(Path(tmp_path), 'c1', dict(records=recs),
                                 agents=[Ag()])
    v = json.loads(next(Path(tmp_path).glob('votes-*.jsonl')).read_text().splitlines()[0])['votes']
    assert v['a']['invalid_motivo'] == 'rationale'
