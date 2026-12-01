# update1 (item D, prioridade ALTA): reproduz o agent_memory_persist_failed
# do instalado (AUDCAD 14:15 / GBPJPY 14:30 BRT, causa PROVADA pelo
# Driver: ValueError:invalid_vote_keys). O perfil do launcher liga
# ODT_MOTIVO_VOTO=1 + ODT_VOTOS_LOG_REAL=1 -> o export emite 'motivo' e
# 'model_configurado' -> a allowlist fail-closed _VOTE_KEYS rejeitava e
# NENHUMA memoria de agente gravava. Fix: as 2 chaves entram na
# allowlist (aditivo; vocabulario fechado; segue no _bounded_json).
import time

import pytest

from engine.storage.forex_agent_settlement_json import (
    _VOTE_KEYS, normalize_agent_settlement, save_agent_settlement,
)

NOW = int(time.time())


def _rec(vote):
    return dict(schema_version=1, memory_id='op:123:analyst',
                conta='DEMO', operation_id='op:123', contract_id=123,
                cycle_id='frxEURUSD:1700', symbol='frxEURUSD',
                direction='CALL', decided_at=NOW - 900,
                settled_at=NOW, result='win', profit=0.94,
                agent='analyst', agent_kind='vote', vote=vote,
                control=None, provenance='demo_verified',
                code_hash='9' * 40)


def test_repro_voto_com_motivo_e_model_configurado_grava(tmp_path):
    vote = {'direction': 'CALL', 'confidence': 0.7, 'status': 'available',
            'model': 'openai/gpt-oss-120b',
            'model_configurado': 'nvidia/nemotron-3-ultra-550b-a55b',
            'rota_real': 'openai/gpt-oss-120b',
            'motivo': 'voto_ok:openai/gpt-oss-120b'}
    antes = dict(vote)
    path = save_agent_settlement(tmp_path, _rec(vote))
    assert path.exists()  # antes do fix: ValueError invalid_vote_keys
    assert set(antes) <= set(_VOTE_KEYS)


def test_chave_desconhecida_segue_fail_closed(tmp_path):
    with pytest.raises(ValueError, match='invalid_vote_keys'):
        normalize_agent_settlement(_rec({'direction': 'CALL',
                                         'chave_inventada': 1}))


def test_motivo_gigante_segue_barrado_pelo_bounded_json(tmp_path):
    with pytest.raises(ValueError):
        normalize_agent_settlement(_rec({'direction': 'CALL',
                                         'motivo': 'x' * 20000}))
