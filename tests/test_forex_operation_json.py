import json
import subprocess
import sys
import pytest
from engine.storage import forex_operation_json as store


def record(**changes):
    return dict(schema_version=1,operation_id='op:1',conta='DEMO',symbol='frxEURUSD',
                direction='CALL',decided_at=1795089600,result='win',profit=0.9,
                confidence=0.6,provenance='hypothetical',code_hash='a'*40) | changes


def test_roundtrip_restart_idempotence_and_account_partition(tmp_path):
    value=record()
    path=store.save_operation(tmp_path,value)
    original=path.read_bytes()
    assert store.save_operation(tmp_path,value)==path
    assert path.read_bytes()==original
    script='import json,sys;from engine.storage.forex_operation_json import load_operation;print(json.dumps(load_operation(sys.argv[1],conta="DEMO",operation_id="op:1"),sort_keys=True))'
    restored=json.loads(subprocess.check_output([sys.executable,'-c',script,str(tmp_path)],text=True))
    assert restored==value
    real=record(conta='REAL',provenance='historical_import')
    real_path=store.save_operation(tmp_path,real)
    assert real_path!=path
    assert store.load_operation(tmp_path,conta='REAL',operation_id='op:1')==real
    with pytest.raises(ValueError,match='operation_conflict'):
        store.save_operation(tmp_path,record(profit=0.8))
    assert path.read_bytes()==original
    assert store.load_operation(tmp_path,conta='DEMO',operation_id='missing') is None


@pytest.mark.parametrize('changes', [dict(token='forbidden'),dict(operation_id='../escape'),
    dict(conta='real'),dict(conta='REAL'),dict(confidence=True),dict(confidence=float('nan')),
    dict(profit=float('inf')),dict(result='pending'),dict(code_hash='bad'),
    dict(symbol='R_100'),dict(decided_at=True)])
def test_invalid_or_secret_fields_rejected(tmp_path,changes):
    with pytest.raises(ValueError):store.save_operation(tmp_path,record(**changes))
    assert not list(tmp_path.rglob('*.json'))


def test_atomic_failure_and_corruption_fail_closed(tmp_path,monkeypatch):
    def fail(*args):raise OSError('fixture')
    with monkeypatch.context() as patch:
        patch.setattr(store.os,'link',fail)
        with pytest.raises(OSError):store.save_operation(tmp_path,record())
    assert not list(tmp_path.rglob('*.json'))
    assert not list(tmp_path.rglob('*.tmp'))
    path=store.save_operation(tmp_path,record())
    path.write_text('{broken')
    with pytest.raises(ValueError):store.load_operation(tmp_path,conta='DEMO',operation_id='op:1')
    with pytest.raises(ValueError):store.save_operation(tmp_path,record())
    assert path.read_text()=='{broken'


def test_symlink_partition_refused(tmp_path):
    outside=tmp_path/'outside';outside.mkdir()
    root=tmp_path/'root';root.mkdir()
    (root/'DEMO').symlink_to(outside,target_is_directory=True)
    with pytest.raises(ValueError,match='symlink_forbidden'):store.save_operation(root,record())
    assert not list(outside.iterdir())
