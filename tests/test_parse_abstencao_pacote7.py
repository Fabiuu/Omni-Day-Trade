import asyncio

import pytest

from engine.agents.llm import abstencao_do_modelo
from engine.agents.directional_contract import ABSENCE, ABSTAIN_CODES


def _j(direction, conf='0.4', rat='"sem entrada"'):
    d = 'null' if direction is None else '"%s"' % direction
    return '{"direction":%s,"confidence":%s,"rationale":%s}' % (d, conf, rat)


@pytest.mark.parametrize('v', [None, 'NONE', 'NA', 'none', 'None', 'na', 'N/A'])
def test_abstencao_reconhecida(v):
    assert abstencao_do_modelo(_j(v)) is True


@pytest.mark.parametrize('resp', [
    _j('CALL'), _j('PUT'), _j('WAIT'), _j('BUY'), _j(''), _j('NONE', '1.5'),
    _j('NONE', '-0.1'), _j('NONE', 'true'), _j('NONE', '0.4', '""'),
    _j('NONE', '0.4', '"  "'), _j('NONE', '"0.4"'),
    '{"approve":false,"confidence":0.3,"rationale":"x"}',
    '{"direction":"NONE","confidence":0.3}',
    '{"direction":"NONE","confidence":0.3,"rationale":"x","extra":1}',
    '[]', 'texto sem json', '', None])
def test_valores_invalidos_nao_viram_abstencao(resp):
    assert abstencao_do_modelo(resp) is False


def test_abstencao_nunca_e_presenca_de_quorum():
    assert 'abstencao_modelo' in ABSENCE
    assert 'abstencao_modelo' not in ABSTAIN_CODES


class _Inner:
    name = 'favor'

    async def analyze(self, c, ctx):
        return None


class _Cli:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = 0

    async def complete(self, system, user, model):
        self.chamadas += 1
        return self.respostas.pop(0)

    async def complete_after_invalid(self, system, user, model, agent=None):
        self.chamadas += 1
        return self.respostas.pop(0)


CTX = {'indicators': {'a': 1}, 'symbol': 'E'}
OK_PUT = '{"direction":"PUT","confidence":0.6,"rationale":"r"}'


def _roda(resps, politica='cego'):
    from engine.agents.base import DirectionalAgent
    cli = _Cli(resps)
    ag = DirectionalAgent(_Inner(), cli, 'm', system_prompt='s',
                          source_keys=('indicators',), tolerant_parse=True,
                          retry_invalid_response=True, retry_policy=politica)
    return asyncio.run(ag.analyze_direction('c', CTX)), cli


def test_flag_off_none_segue_o_legado_com_failover(monkeypatch):
    monkeypatch.delenv('ODT_PARSE_ABSTENCAO', raising=False)
    # legado: NONE e invalido, 1 retry, failover; a 2a rota vota PUT
    r, cli = _roda([_j('NONE'), _j('NONE'), OK_PUT])
    assert r['status'] == 'available' and r['direction'] == 'PUT'
    assert cli.chamadas == 3


def test_flag_on_none_vira_abstencao_sem_failover_e_sem_voto(monkeypatch):
    monkeypatch.setenv('ODT_PARSE_ABSTENCAO', '1')
    r, cli = _roda([_j('NONE'), OK_PUT])
    assert r == dict(status='unavailable', direction=None, confidence=None,
                     rationale='', reason_code='abstencao_modelo')
    assert cli.chamadas == 1          # sem retry nem failover


def test_flag_on_valor_invalido_segue_invalid_response(monkeypatch):
    monkeypatch.setenv('ODT_PARSE_ABSTENCAO', '1')
    r, cli = _roda([_j('WAIT'), _j('WAIT'), _j('WAIT')])
    assert r['reason_code'] == 'invalid_response' and cli.chamadas == 3


def test_flag_on_approve_sem_direction_continua_rejeitada(monkeypatch):
    monkeypatch.setenv('ODT_PARSE_ABSTENCAO', '1')
    ap = '{"approve":false,"confidence":0.3,"rationale":"x"}'
    r, _ = _roda([ap, ap, ap])
    assert r['reason_code'] == 'invalid_response'
