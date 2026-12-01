"""zz28b: uso_provedor sai no export de voto OK (bug do zz27: o bloco ficou
dentro do if de invalid_response)."""
import asyncio
import json
from engine.agents.base import DirectionalAgent
import scripts.aceite_1_live_demo as m

VOTO = '{"direction":"CALL","confidence":0.7,"rationale":"fluxo comprador"}'
USO = dict(prompt_chars=10, prompt_sha16='ab' * 8, prompt_tokens=5,
           completion_tokens=7, finish_uso='stop', reasoning_chars=0)


class _Cli:
    def __init__(self):
        self.last_uso = None

    async def complete(self, system, user, model):
        self.last_uso = dict(USO)
        return VOTO


class _Inner:
    name = 'favor'


def _ag():
    return DirectionalAgent(_Inner(), _Cli(), 'm', system_prompt='json',
                            source_keys=('fechamentos',))


def test_agente_guarda_uso_no_voto_ok_e_zera_no_seguinte():
    ag = _ag()
    r = asyncio.run(ag.analyze_direction(
        'c', {'fechamentos': [1.1], 'symbol': 'EURUSD'}))
    assert r['status'] == 'available' and ag.last_uso_provedor == USO
    asyncio.run(ag.analyze_direction('c', {'fechamentos': [], 'symbol': 'E'}))
    assert ag.last_uso_provedor is None


def test_export_traz_uso_provedor_em_voto_ok(tmp_path):
    ag = _ag()
    asyncio.run(ag.analyze_direction(
        'c', {'fechamentos': [1.1], 'symbol': 'EURUSD'}))
    ag.name = 'favor'
    collected = {'records': {'favor': dict(
        status='available', direction='CALL', confidence=0.7,
        rationale='x', reason_code='call')}}
    m._export_votes_jsonl(tmp_path, 'E:1:2', collected, agents=[ag],
                          utc=lambda: 1760000000.0)
    linha = json.loads((tmp_path / 'votes-utc-2025-10-09.jsonl')
                       .read_text().splitlines()[0])
    assert linha['votes']['favor']['uso_provedor'] == USO
