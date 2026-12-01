"""v22x37zl (decisão registrada, A): REAL grava com conta e proveniencia proprias
(real_verified); DEMO segue byte-identico; misturas sao recusadas."""
import pytest
from engine.storage.forex_agent_settlement_json import (
    normalize_agent_settlement, save_agent_settlement, load_agent_settlement)
from engine.storage.forex_operation_json import (
    normalize_operation, save_operation, load_operation)
from tests.test_v22x23_agent_settlement_memories import _record

H = 'a' * 40


def _op(**kw):
    r = dict(schema_version=1, operation_id='op:9', conta='REAL',
             symbol='frxEURUSD', direction='CALL', decided_at=1795000000,
             result='win', profit=3.15, confidence=None,
             provenance='real_verified', code_hash=H)
    r.update(kw)
    return r


def test_operacao_real_com_real_verified_ok_e_vai_para_ops_real(tmp_path):
    save_operation(tmp_path, _op())
    assert (tmp_path / 'REAL').is_dir() and not (tmp_path / 'DEMO').exists()
    assert load_operation(tmp_path, conta='REAL', operation_id='op:9')['provenance'] == 'real_verified'


@pytest.mark.parametrize('kw,msg', [
    (dict(provenance='demo_verified'), 'real_history_only'),
    (dict(conta='DEMO'), 'invalid_provenance'),
])
def test_operacao_mistura_recusada(kw, msg):
    with pytest.raises(ValueError, match=msg):
        normalize_operation(_op(**kw))


def test_memoria_agente_real_vai_para_agents_memory_real(tmp_path):
    rec = _record()
    rec['conta'] = 'REAL'
    rec['provenance'] = 'real_verified'
    path = save_agent_settlement(tmp_path, rec)
    assert path.parent.name == 'REAL' and not (tmp_path / 'DEMO').exists()
    got = load_agent_settlement(tmp_path, memory_id=rec['memory_id'], conta='REAL')
    assert got['provenance'] == 'real_verified' and got['conta'] == 'REAL'
    assert load_agent_settlement(tmp_path, memory_id=rec['memory_id']) is None


def test_memoria_agente_real_com_proveniencia_demo_recusada():
    rec = _record()
    rec['conta'] = 'REAL'
    with pytest.raises(ValueError, match='demo_only'):
        normalize_agent_settlement(rec)
    rec = _record()
    rec['provenance'] = 'real_verified'
    with pytest.raises(ValueError, match='invalid_provenance'):
        normalize_agent_settlement(rec)


def test_memoria_demo_inalterada(tmp_path):
    rec = _record()
    path = save_agent_settlement(tmp_path, rec)
    assert path.parent.name == 'DEMO'
    assert load_agent_settlement(tmp_path, memory_id=rec['memory_id'])['conta'] == 'DEMO'
