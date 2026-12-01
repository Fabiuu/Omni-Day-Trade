"""v22x37zz28u (decisão registrada): o export de votos emite chaves aditivas
(rota_real, uso_provedor, rationale_truncada_de, invalid_*, falha_clara).
O normalizador de memoria as aceita (8 chaves) e segue fail-closed para
chave desconhecida. Usa votos REAIS do soak 9634 (GBPCAD/USDJPY)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine.storage.forex_agent_settlement_json import (  # noqa
    _VOTE_KEYS, normalize_agent_settlement, save_agent_settlement,
    load_agent_settlement)

DADOS = Path(__file__).resolve().parent / 'data' / (
    'votes_soak_9634_amostra.jsonl')
NOVAS = {'rota_real', 'uso_provedor', 'rationale_truncada_de',
         'invalid_class', 'invalid_motivo', 'invalid_origem',
         'invalid_provedor', 'falha_clara'}
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112  # noqa
import scripts.aceite_1_live_demo as _runner  # noqa
# mesmo extra_symbols do runner no soak (universo 25 menos o trio)
XS = frozenset(FOREX_UNIVERSE_20261112 - _runner.PAIRS)


def _rec(agente, voto, symbol='frxGBPCAD', n=1):
    return dict(schema_version=1, memory_id='op:%d:%s' % (n, agente),
                conta='DEMO', operation_id='op:%d' % n, contract_id=n,
                cycle_id='frxGBPCAD:1795808640:1795808700', symbol=symbol,
                direction='CALL', decided_at=10, settled_at=20,
                result='win', profit=0.81, agent=agente,
                agent_kind='vote', vote=voto, control=None,
                provenance='demo_verified', code_hash='a' * 40)


def _linhas():
    return [json.loads(x) for x in DADOS.read_text(
        encoding='utf-8').splitlines() if x.strip()]


def test_as_8_chaves_estao_na_lista():
    assert NOVAS <= set(_VOTE_KEYS)


def test_votos_reais_do_soak_normalizam_e_gravam(tmp_path):
    linhas = _linhas()
    assert linhas
    vistas = set()
    n = 0
    for linha in linhas:
        for agente, voto in sorted(linha['votes'].items()):
            vistas |= set(voto) & NOVAS
            n += 1
            rec = _rec(agente, voto, n=n)
            out = normalize_agent_settlement(rec, extra_symbols=XS)
            assert out['vote']['direction'] == voto['direction']
            save_agent_settlement(tmp_path, rec, extra_symbols=XS)
            back = load_agent_settlement(
                tmp_path, memory_id=rec['memory_id'], extra_symbols=XS)
            assert back['vote'].get('rota_real') == voto.get('rota_real')
    # o export real traz as chaves que derrubaram a memoria
    assert {'rota_real', 'uso_provedor'} <= vistas


def test_todas_as_8_chaves_juntas_passam():
    voto = dict(direction='CALL', confidence=0.7, rationale='r',
                model='m', latency_s=1.0, status='available',
                reason_code=None)
    for k in NOVAS:
        voto[k] = 'x'
    assert normalize_agent_settlement(_rec('favor', voto),
                                      extra_symbols=XS)


def test_chave_desconhecida_segue_fail_closed():
    voto = dict(direction='CALL', confidence=0.7, rationale='r',
                model='m', latency_s=1.0, status='available',
                reason_code=None, chave_que_nao_existe='x')
    with pytest.raises(ValueError, match='invalid_vote_keys'):
        normalize_agent_settlement(_rec('favor', voto), extra_symbols=XS)


def test_export_real_nao_emite_chave_fora_das_permitidas():
    for linha in _linhas():
        for voto in linha['votes'].values():
            assert set(voto) <= set(_VOTE_KEYS), set(voto) - set(_VOTE_KEYS)
