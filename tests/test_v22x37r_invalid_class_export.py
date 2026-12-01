import asyncio
import json
from pathlib import Path

import test_aceite1_live_dry_run as f

runner = f.runner


class _Ag:
    def __init__(self, name, cls):
        self.name = name
        self.model = 'm'
        self.last_latency_s = 0.1
        self.last_invalid_class = cls


def _linha(tmp_path, agents, records):
    runner._export_votes_jsonl(
        Path(tmp_path), 'c1', dict(records=records), agents=agents)
    arq = list(Path(tmp_path).glob('votes-*.jsonl'))
    assert len(arq) == 1
    return json.loads(arq[0].read_text().splitlines()[0])


def test_invalid_class_vai_ao_artefato_so_a_classe(tmp_path):
    rec = {'a': dict(action=None, confidence=None, status='unavailable',
                     reason_code='invalid_response'),
           'b': dict(action='CALL', confidence=0.7, status='available',
                     reason_code='call'),
           'c': dict(action=None, confidence=None, status='unavailable',
                     reason_code='timeout')}
    ag = [_Ag('a', 'ValueError'), _Ag('b', 'ValueError'),
          _Ag('c', 'TypeError')]
    v = _linha(tmp_path, ag, rec)['votes']
    assert v['a']['invalid_class'] == 'ValueError'
    assert 'invalid_class' not in v['b']
    assert 'invalid_class' not in v['c']


def test_classe_nao_identificador_nao_vaza(tmp_path):
    rec = {'a': dict(action=None, confidence=None, status='unavailable',
                     reason_code='invalid_response')}
    v = _linha(tmp_path, [_Ag('a', 'segredo com espaco')], rec)['votes']
    assert 'invalid_class' not in v['a']
    assert 'segredo' not in json.dumps(v)
