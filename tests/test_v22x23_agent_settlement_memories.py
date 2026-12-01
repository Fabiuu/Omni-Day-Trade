"""v22x23 (decisão registrada): memorias individuais dos 11 agentes no
settlement confirmado. Fonte = export votes-*.jsonl REAL do ciclo;
identidade 'op:<cid>:<agente>' idempotente; divergencia = conflito
fail-closed; ausencia do export = log honesto, sem memoria fabricada.
"""
import json
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner
from engine.storage.forex_agent_settlement_json import (
    load_agent_settlement, normalize_agent_settlement, save_agent_settlement)


CODE_HASH = 'a' * 40
CID = 21551855399
CYCLE_ID = 'frxEURUSD:1795431540:1795431600'
ENTRY_S = 1795431600
DECIDED_AT = 1795431598
SETTLED_AT = 1795431660


def _vote(direction='CALL'):
    return {'direction': direction, 'confidence': 0.81,
            'rationale': 'tendencia de alta no candle', 'model': 'm1',
            'latency_s': 0.42, 'status': 'ok', 'reason_code': None,
            'reason_detail': None, 'input_snapshot': {'candle': 1}}


def _record(agent='Kobe', *, agent_kind='vote'):
    return dict(schema_version=1, memory_id='op:%d:%s' % (CID, agent),
                conta='DEMO', operation_id='op:%d' % CID, contract_id=CID,
                cycle_id=CYCLE_ID, symbol='frxEURUSD', direction='CALL',
                decided_at=DECIDED_AT, settled_at=SETTLED_AT,
                result='win', profit=0.72, agent=agent,
                agent_kind=agent_kind,
                vote=_vote() if agent_kind == 'vote' else None,
                control={'window_s': 60} if agent_kind == 'control' else None,
                provenance='demo_verified', code_hash=CODE_HASH)


def _export_line():
    return {'cycle_id': CYCLE_ID, 'ts': DECIDED_AT,
            'votes': {'Kobe': _vote('CALL'), 'Hibana': _vote('CALL'),
                      'Mamoru': _vote('PUT')},
            'controles': {'analyst_context_score': {'score': 0.9},
                          'entry_timer': {'window_s': 60}}}


def _write_export(work_root, line, *, day='2026-11-23'):
    path = Path(work_root) / ('votes-%s.jsonl' % day)
    path.write_text(json.dumps(line) + '\n', encoding='utf-8')
    return path


# --- modulo puro -----------------------------------------------------------

def test_normalize_valido_arredonda_profit():
    rec = normalize_agent_settlement(_record())
    assert rec['profit'] == 0.72
    assert rec['memory_id'] == 'op:%d:Kobe' % CID


def test_save_load_roundtrip_e_idempotente(tmp_path):
    path = save_agent_settlement(tmp_path, _record())
    assert save_agent_settlement(tmp_path, _record()) == path
    loaded = load_agent_settlement(tmp_path, memory_id='op:%d:Kobe' % CID)
    assert loaded['agent'] == 'Kobe'
    assert loaded['vote']['direction'] == 'CALL'


def test_conflito_mesma_identidade_payload_divergente(tmp_path):
    save_agent_settlement(tmp_path, _record())
    divergente = _record()
    divergente['profit'] = -1.0
    divergente['result'] = 'loss'
    with pytest.raises(ValueError, match='agent_memory_conflict'):
        save_agent_settlement(tmp_path, divergente)


def test_demo_only():
    rec = _record()
    rec['conta'] = 'REAL'
    with pytest.raises(ValueError, match='demo_only'):
        normalize_agent_settlement(rec)


def test_identidade_amarrada():
    rec = _record()
    rec['memory_id'] = 'op:%d:Outro' % CID
    with pytest.raises(ValueError, match='memory_identity_mismatch'):
        normalize_agent_settlement(rec)


def test_vote_exige_payload_e_chaves_conhecidas():
    rec = _record()
    rec['vote'] = {'direction': 'CALL', 'surpresa': 1}
    with pytest.raises(ValueError, match='invalid_vote_keys'):
        normalize_agent_settlement(rec)
    rec = _record()
    rec['control'] = {'x': 1}
    with pytest.raises(ValueError, match='vote_payload_required'):
        normalize_agent_settlement(rec)


def test_controle_nao_vira_voto():
    rec = normalize_agent_settlement(_record('entry_timer',
                                             agent_kind='control'))
    assert rec['vote'] is None
    assert rec['control'] == {'window_s': 60}


def test_rejeita_provenance_e_hash_invalidos():
    rec = _record()
    rec['provenance'] = 'estimated'
    with pytest.raises(ValueError, match='invalid_provenance'):
        normalize_agent_settlement(rec)
    rec = _record()
    rec['code_hash'] = 'zzz'
    with pytest.raises(ValueError, match='invalid_code_hash'):
        normalize_agent_settlement(rec)


def test_settled_antes_de_decided_e_profit_invalido():
    rec = _record()
    rec['settled_at'] = DECIDED_AT - 1
    with pytest.raises(ValueError, match='settled_before_decided'):
        normalize_agent_settlement(rec)
    rec = _record()
    rec['profit'] = float('nan')
    with pytest.raises(ValueError, match='invalid_profit'):
        normalize_agent_settlement(rec)


# --- helpers do runner -----------------------------------------------------

def test_busca_export_match_exato_por_cycle_id(tmp_path):
    _write_export(tmp_path, _export_line())
    linha = runner._busca_votes_export(tmp_path, cycle_id=CYCLE_ID,
                                       symbol='frxEURUSD', entry_s=None,
                                       decided_at=DECIDED_AT,
                                       settled_at=SETTLED_AT)
    assert linha['cycle_id'] == CYCLE_ID


def test_busca_export_drain_casa_symbol_e_entry_s(tmp_path):
    _write_export(tmp_path, _export_line())
    linha = runner._busca_votes_export(tmp_path, cycle_id=None,
                                       symbol='frxEURUSD', entry_s=ENTRY_S,
                                       decided_at=DECIDED_AT,
                                       settled_at=SETTLED_AT)
    assert linha is not None
    # entry_s divergente NUNCA casa: anchor nao e inventado
    assert runner._busca_votes_export(tmp_path, cycle_id=None,
                                      symbol='frxEURUSD',
                                      entry_s=ENTRY_S + 900,
                                      decided_at=DECIDED_AT,
                                      settled_at=SETTLED_AT) is None


def test_persist_grava_votos_e_controles_do_export(tmp_path):
    _write_export(tmp_path, _export_line())
    logs = []

    def log_cycle(**kw):
        logs.append(kw)

    ids = runner._persist_agent_settlement_memories(
        tmp_path, cycle_id=CYCLE_ID, symbol='frxEURUSD', direction='CALL',
        decided_at=DECIDED_AT, cid=CID, result='win', profit=0.72,
        settled_at=SETTLED_AT, code_hash=CODE_HASH, log_cycle=log_cycle)
    assert sorted(ids) == ['op:%d:Hibana' % CID, 'op:%d:Kobe' % CID,
                           'op:%d:Mamoru' % CID,
                           'op:%d:analyst_context_score' % CID,
                           'op:%d:entry_timer' % CID]
    kobe = load_agent_settlement(tmp_path / 'agents-memory',
                                 memory_id='op:%d:Kobe' % CID)
    assert kobe['agent_kind'] == 'vote'
    assert kobe['result'] == 'win'
    timer = load_agent_settlement(tmp_path / 'agents-memory',
                                  memory_id='op:%d:entry_timer' % CID)
    assert timer['agent_kind'] == 'control'
    assert timer['vote'] is None
    assert logs[-1]['gate_reason'] == 'agent_memory_settled'
    assert logs[-1]['memorias'] == 5
    # replay do reconcile e idempotente
    assert runner._persist_agent_settlement_memories(
        tmp_path, cycle_id=CYCLE_ID, symbol='frxEURUSD', direction='CALL',
        decided_at=DECIDED_AT, cid=CID, result='win', profit=0.72,
        settled_at=SETTLED_AT, code_hash=CODE_HASH,
        log_cycle=log_cycle) == ids


def test_persist_sem_export_log_honesto_sem_memoria(tmp_path):
    logs = []

    def log_cycle(**kw):
        logs.append(kw)

    ids = runner._persist_agent_settlement_memories(
        tmp_path, cycle_id=CYCLE_ID, symbol='frxEURUSD', direction='CALL',
        decided_at=DECIDED_AT, cid=CID, result='win', profit=0.72,
        settled_at=SETTLED_AT, code_hash=CODE_HASH, log_cycle=log_cycle)
    assert ids == []
    assert logs[0]['gate_reason'] == 'agent_memory_votes_unavailable'
    assert not (tmp_path / 'agents-memory').exists()


def test_persist_no_drain_casa_por_entry_s(tmp_path):
    _write_export(tmp_path, _export_line())
    ids = runner._persist_agent_settlement_memories(
        tmp_path, cycle_id=None, symbol='frxEURUSD', direction='CALL',
        decided_at=DECIDED_AT, cid=CID, result='win', profit=0.72,
        settled_at=SETTLED_AT, code_hash=CODE_HASH, entry_s=ENTRY_S,
        log_cycle=None)
    assert len(ids) == 5


# --- v22x32 (registro): input_refs do agente no settlement ---------

def _contexts_fumi_reais():
    """Pacote no formato REAL que o export consome (local_source_context
    .forex_context -> contexts['analyst_news']['forex_news_packet'])."""
    return {'analyst_news': {'forex_news_packet': {
        'news_items': [
            {'source': 'forexfactory', 'link': 'https://ff/1',
             'title': 'EUR CPI acima do esperado'},
            {'source': 'forexfactory', 'link': 'https://ff/2',
             'title': 'Discurso do BCE'},
        ],
        'global_news_items': [
            {'source': 'gdelt', 'source_ref': 'g-123',
             'payload': {'title': 'Risco global em alta'},
             'consumption_scope': 'contexto'},
        ],
    }}}


def test_persist_settlement_com_export_real_fumi_input_refs(tmp_path):
    # Repro do bug 13:31: o export do agente (280ccee) traz input_refs no
    # voto analyst_news; a allowlist rejeitava e a persistencia morria
    # RC 1 DEPOIS do settlement financeiro aplicar. O teste gera o
    # input_refs pelo MESMO caminho do export (_input_refs_fumi sobre o
    # pacote real), grava a linha votes-*.jsonl e fecha as memorias.
    refs = runner._input_refs_fumi(_contexts_fumi_reais())
    assert refs and refs[0]['id'] == 'https://ff/1'
    linha = _export_line()
    voto_fumi = _vote('CALL')
    voto_fumi['input_refs'] = refs
    linha['votes']['analyst_news'] = voto_fumi
    _write_export(tmp_path, linha)
    ids = runner._persist_agent_settlement_memories(
        tmp_path, cycle_id=CYCLE_ID, symbol='frxEURUSD', direction='CALL',
        decided_at=DECIDED_AT, cid=CID, result='win', profit=0.72,
        settled_at=SETTLED_AT, code_hash=CODE_HASH, log_cycle=None)
    assert 'op:%d:analyst_news' % CID in ids
    fumi = load_agent_settlement(tmp_path / 'agents-memory',
                                 memory_id='op:%d:analyst_news' % CID)
    assert fumi['vote']['input_refs'][0]['source'] == 'forexfactory'
    assert fumi['vote']['input_refs'][2]['scope'] == 'contexto'
    assert fumi['result'] == 'win'
    # as demais chaves desconhecidas seguem rejeitadas (fail-closed)
    rec = _record()
    rec['vote']['chave_inventada'] = 1
    with pytest.raises(ValueError):
        normalize_agent_settlement(rec)
