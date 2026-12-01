"""update1 (decisão registrada, 30/11): reprocesso AUDCAD gravou 10/12 e morreu
em ValueError:agent_memory_conflict. Causa PROVADA: com ODT_VOTOS_LOG_REAL=1
o export (f2866cb6, 29/11 23:42) emite analyst_volatility (Raiden) como
VOTO (records) E como CONTROLE (copia) no mesmo ciclo; a persistencia usava
a mesma identidade op:<cid>:analyst_volatility para os dois payloads
(fail-closed, corretamente). Em 23/11 nem o codigo nem a flag existiam.
Fix: a copia de controle e subconjunto do voto; quando o agente tem voto
no ciclo, a copia de controle e pulada. Fail-closed NAO afrouxado:
payload divergente na mesma identidade segue conflito.
"""
import json
from pathlib import Path

import pytest

from scripts import aceite_1_live_demo as motor


def _voto():
    return {'status': 'available', 'direction': 'CALL', 'confidence': 0.71,
            'model': 'openai/gpt-oss-120b',
            'model_configurado': 'nvidia/nemotron-3-ultra',
            'motivo': 'direcao_alta_confianca', 'reason_code': None}


def _linha_hoje(cid):
    """Shape REAL de hoje (30/11): 9 votos com Raiden dentro + controles
    com a copia do Raiden (status/reason) + entry_timer + Atlas."""
    votos = {p: _voto() for p in (
        'analyst_chart', 'analyst_context', 'analyst_flow', 'analyst_news',
        'analyst_sentiment', 'analyst_session', 'analyst_technical',
        'analyst_trend', 'analyst_volatility')}
    controles = {
        'analyst_context_score': {'nome': 'Atlas', 'status': 'available',
                                  'ajuste': 0},
        'analyst_volatility': {'nome': 'Raiden', 'status': 'available',
                               'reason_code': None, 'reason_detail': None},
        'entry_timer': {'nome': 'Tokei', 'status': 'available'},
    }
    return {'cycle_id': 'frxAUDCAD:%d' % cid, 'votes': votos,
            'controles': controles}


def _persiste(tmp_path, monkeypatch, linha, cid):
    monkeypatch.setattr(motor, '_busca_votes_export', lambda *a, **k: linha)
    return motor._persist_agent_settlement_memories_core(
        tmp_path, symbol='frxAUDCAD', direction='CALL', decided_at=1000,
        cid=cid, result='win', profit=0.87, settled_at=2000,
        code_hash='0' * 40, cycle_id=linha['cycle_id'], entry_s=900,
        extra_symbols=frozenset({'frxAUDCAD'}))


def _le(tmp_path, cid, agente):
    from engine.storage.forex_agent_settlement_json import (
        load_agent_settlement)
    rec = load_agent_settlement(
        tmp_path / 'agents-memory',
        memory_id='op:%d:%s' % (cid, agente),
        extra_symbols=frozenset({'frxAUDCAD'}))
    assert rec is not None, 'memoria %s nao gravada' % agente
    return rec


def test_raiden_voto_e_controle_no_mesmo_ciclo_nao_conflita(tmp_path,
                                                            monkeypatch):
    """Reproducao do shape de hoje: antes do fix, ValueError
    agent_memory_conflict; agora grava 11 memorias (9 votos + 2 controles
    proprios) e a identidade do Raiden fica com o VOTO (mais rico)."""
    ids = _persiste(tmp_path, monkeypatch, _linha_hoje(1), 1)
    assert len(ids) == 11
    rec = _le(tmp_path, 1, 'analyst_volatility')
    assert rec['agent_kind'] == 'vote'
    assert rec['vote']['direction'] == 'CALL'
    tokei = _le(tmp_path, 1, 'entry_timer')
    assert tokei['agent_kind'] == 'control'


def test_raiden_ausente_do_record_segue_como_controle(tmp_path, monkeypatch):
    """Cenario de 23/11 (Raiden fora dos records): a copia de controle
    segue gravada com a identidade propria, como antes."""
    linha = _linha_hoje(2)
    del linha['votes']['analyst_volatility']
    linha['controles']['analyst_volatility'] = {
        'nome': 'Raiden', 'status': 'ausente_no_record'}
    ids = _persiste(tmp_path, monkeypatch, linha, 2)
    assert len(ids) == 11
    rec = _le(tmp_path, 2, 'analyst_volatility')
    assert rec['agent_kind'] == 'control'
    assert rec['control']['status'] == 'ausente_no_record'


def test_conflito_real_segue_fail_closed(tmp_path, monkeypatch):
    """SEM afrouxar: payload divergente na mesma identidade = conflito."""
    _persiste(tmp_path, monkeypatch, _linha_hoje(3), 3)
    linha2 = _linha_hoje(3)
    linha2['votes']['analyst_chart']['direction'] = 'PUT'
    with pytest.raises(ValueError, match='agent_memory_conflict'):
        _persiste(tmp_path, monkeypatch, linha2, 3)
