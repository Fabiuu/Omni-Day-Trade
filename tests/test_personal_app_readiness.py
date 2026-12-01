"""Offline contract canaries; no artifact, Windows or permission verification."""
import ast
import copy
import importlib.util
from pathlib import Path
import pytest
from portable import personal_app_readiness as m

IDENT = dict(commit='a'*40, tree='b'*40, target_id='c'*64)
FLAGS = dict(release_ready=False, install_allowed=False, build_allowed=False,
             deploy_allowed=False, execution_allowed=False, purchase_gate=False,
             actions_enabled=False, calibrated=False, read_only=True, display_only=True)
GATES = ('full_app_source','dependency_runtime_lock','windows_runtime_acceptance',
         'manual_lifecycle','resource_budget','backup_restore','private_panel_access',
         'display_receiver_wiring','offline_operational_guards','package_inventory')
WINDOWS = set(GATES[2:8])

def rec(gate=GATES[0], **changes):
    row = dict(IDENT, gate=gate, profile='PERSONAL_FULL_APP', artifact_sha256='d'*64,
               outcome='PASS', execution_platform='WINDOWS')
    row.update(changes)
    return row

def assess(rows=None, identity=None):
    return m.assess_personal_app_release(dict(IDENT) if identity is None else identity, [] if rows is None else rows)

def blocked(report):
    assert report['status']=='BLOCKED'
    assert report['reason']=='NO_INDEPENDENT_ACCEPTANCE'
    assert report['verification']=='CALLER_ASSERTIONS_ONLY'
    assert all(report[k] is v for k,v in FLAGS.items())

def test_empty_exact_closed_output():
    got=assess()
    assert got == dict(v='PERSONAL_APP_RELEASE_READINESS_V1',expected_identity=IDENT,
        gates=[dict(gate=g,status='UNKNOWN',reason='NO_EVIDENCE',artifact_sha256=None) for g in GATES],
        status='BLOCKED',reason='NO_INDEPENDENT_ACCEPTANCE',verification='CALLER_ASSERTIONS_ONLY',**FLAGS)
    assert m.validate_report_structure(got) is True

@pytest.mark.parametrize('gate',GATES)
@pytest.mark.parametrize('outcome,status,reason',[
    ('PASS','REPORTED_ONLY','UNVERIFIED_PASS_CLAIM'),
    ('FAIL','BLOCKED','REPORTED_FAILURE'),('UNKNOWN','UNKNOWN','REPORTED_UNKNOWN')])
def test_each_gate_outcome(gate,outcome,status,reason):
    got=assess([rec(gate,outcome=outcome)]); blocked(got)
    assert got['gates'][GATES.index(gate)] == dict(gate=gate,status=status,reason=reason,artifact_sha256='d'*64)
    assert all(row['reason']=='NO_EVIDENCE' for row in got['gates'] if row['gate']!=gate)
    assert m.validate_report_structure(got)

def test_ten_fabricated_pass_claims_cannot_grant_permission():
    got=assess([rec(g) for g in GATES]); blocked(got)
    assert all(row['status']=='REPORTED_ONLY' for row in got['gates'])
    assert m.validate_report_structure(got)
    # The API never reads a digest's artifact or knows whether this target exists.
    assert assess([rec(g) for g in GATES])==got

@pytest.mark.parametrize('gate',GATES)
@pytest.mark.parametrize('outcome',['PASS','FAIL','UNKNOWN'])
def test_legacy_always_blocked(gate,outcome):
    row=assess([rec(gate,profile='LEGACY_LIGHTWEIGHT_COLLECTOR',outcome=outcome)])['gates'][GATES.index(gate)]
    assert (row['status'],row['reason'])==('BLOCKED','WRONG_PRODUCT_SCOPE')

@pytest.mark.parametrize('key,value',[('commit','e'*40),('tree','e'*40),('target_id','e'*64)])
@pytest.mark.parametrize('outcome',['PASS','FAIL','UNKNOWN'])
def test_each_identity_mismatch_before_unknown(key,value,outcome):
    row=assess([rec(outcome=outcome,**{key:value})])['gates'][0]
    assert row['reason']=='IDENTITY_MISMATCH'

@pytest.mark.parametrize('gate',GATES)
@pytest.mark.parametrize('outcome',['PASS','FAIL','UNKNOWN'])
def test_windows_platform_precedes_outcome(gate,outcome):
    row=assess([rec(gate,outcome=outcome,execution_platform='OFFLINE_STATIC')])['gates'][GATES.index(gate)]
    expected='WINDOWS_NOT_OBSERVED' if gate in WINDOWS else {'PASS':'UNVERIFIED_PASS_CLAIM','FAIL':'REPORTED_FAILURE','UNKNOWN':'REPORTED_UNKNOWN'}[outcome]
    assert row['reason']==expected

@pytest.mark.parametrize('outcome',['PASS','FAIL','UNKNOWN'])
def test_combined_blocker_precedence(outcome):
    r=rec(GATES[2],outcome=outcome,profile='LEGACY_LIGHTWEIGHT_COLLECTOR',commit='f'*40,execution_platform='OFFLINE_STATIC')
    def reason():return assess([r])['gates'][2]['reason']
    assert reason()=='WRONG_PRODUCT_SCOPE'
    r['profile']='PERSONAL_FULL_APP';assert reason()=='IDENTITY_MISMATCH'
    r['commit']=IDENT['commit'];assert reason()=='WINDOWS_NOT_OBSERVED'

class S(str):pass
class L(list):pass
class D(dict):pass
class I(int):pass

@pytest.mark.parametrize('bad',[True,False,None,0,I(1),1.5,float('nan'),float('inf'),(),set(),lambda:None,D(IDENT)])
def test_bad_identity_container(bad):
    with pytest.raises(ValueError,match='^(INVALID_INPUT|LIMIT_EXCEEDED)$'):m.assess_personal_app_release(bad,[])

@pytest.mark.parametrize('bad',[True,None,0,{},(),L(),lambda:None])
def test_bad_record_list(bad):
    with pytest.raises(ValueError,match='^(INVALID_INPUT|LIMIT_EXCEEDED)$'):m.assess_personal_app_release(IDENT,bad)

@pytest.mark.parametrize('key',['commit','tree','target_id'])
@pytest.mark.parametrize('bad',[None,True,[],{},S('a'*40),'A'*40,'a'*39,'g'*40,'ａ'*40,'a'*40+'\n','\ud800'])
def test_bad_identity_fields(key,bad):
    identity=dict(IDENT);identity[key]=bad
    with pytest.raises(ValueError,match='^(INVALID_INPUT|LIMIT_EXCEEDED)$'):assess(identity=identity)

@pytest.mark.parametrize('key',list(rec()))
@pytest.mark.parametrize('bad',[None,True,[],{},0,1.5,S('PASS'),'\ud800','x'*8193])
def test_bad_record_fields(key,bad):
    with pytest.raises(ValueError,match='^(INVALID_INPUT|LIMIT_EXCEEDED)$'):assess([rec(**{key:bad})])

@pytest.mark.parametrize('mutator',[
    lambda r:r.update(extra='secret'),lambda r:r.pop('outcome'),lambda r:r.update({S('gate'):S(GATES[0])}),
    lambda r:r.update(artifact_sha256='d'*64+'\n'),lambda r:r.update(artifact_sha256='D'*64),
    lambda r:r.update(gate='not_a_gate'),lambda r:r.update(profile='FULL'),lambda r:r.update(outcome='READY'),
    lambda r:r.update(execution_platform='LINUX')])
def test_closed_records(mutator):
    row=rec();mutator(row)
    with pytest.raises(ValueError,match='^(INVALID_INPUT|LIMIT_EXCEEDED)$'):assess([row])

@pytest.mark.parametrize('bad',[D(rec()),(),True,{'gate':GATES[0]}])
def test_exact_record_container(bad):
    with pytest.raises(ValueError,match='^(INVALID_INPUT|LIMIT_EXCEEDED)$'):assess([bad])

def test_duplicates_and_too_many():
    with pytest.raises(ValueError,match='^INVALID_INPUT$'):assess([rec(),rec()])
    with pytest.raises(ValueError,match='^LIMIT_EXCEEDED$'):assess([rec() for _ in range(11)])

def test_deterministic_permutation_and_alias_isolation():
    identity=dict(IDENT);rows=[rec(g) for g in GATES]; saved=copy.deepcopy(rows)
    a=assess(rows,identity);b=assess(list(reversed(rows)),identity)
    assert a==b and [r['gate'] for r in a['gates']]==list(GATES)
    assert rows==saved and identity==IDENT
    identity['commit']='f'*40;rows[0]['artifact_sha256']='e'*64
    assert a['expected_identity']==IDENT and a['gates'][0]['artifact_sha256']=='d'*64
    a['expected_identity']['tree']='f'*40;a['gates'][0]['reason']='forged'
    assert b['expected_identity']==IDENT and b['gates'][0]['reason']=='UNVERIFIED_PASS_CLAIM'

def test_report_is_never_evidence():
    r=assess([rec()])
    for records in [r,[r]]:
        with pytest.raises(ValueError,match='^(INVALID_INPUT|LIMIT_EXCEEDED)$'):assess(records)

@pytest.mark.parametrize('key',list(FLAGS))
@pytest.mark.parametrize('bad',[True,False,0,1,None,[],S('False')])
def test_validator_permission_flags_exact(key,bad):
    r=assess();r[key]=bad
    assert m.validate_report_structure(r) is (bad is FLAGS[key])

@pytest.mark.parametrize('key',['v','status','reason','verification'])
@pytest.mark.parametrize('bad',[None,[],{},True,S('BLOCKED'),'forged'])
def test_validator_constants(key,bad):
    r=assess();r[key]=bad;assert m.validate_report_structure(r) is False

@pytest.mark.parametrize('key',['gate','status','reason','artifact_sha256'])
@pytest.mark.parametrize('bad',[[],{},True,0,S('UNKNOWN'),'\ud800'])
def test_validator_malformed_row_never_raises(key,bad):
    r=assess();r['gates'][0][key]=bad;assert m.validate_report_structure(r) is False

@pytest.mark.parametrize('status,reason',[
    ('UNKNOWN','REPORTED_UNKNOWN'),('BLOCKED','WRONG_PRODUCT_SCOPE'),('BLOCKED','IDENTITY_MISMATCH'),
    ('BLOCKED','WINDOWS_NOT_OBSERVED'),('BLOCKED','REPORTED_FAILURE'),('REPORTED_ONLY','UNVERIFIED_PASS_CLAIM')])
def test_validator_digest_pairs(status,reason):
    r=assess();row=r['gates'][0];row.update(status=status,reason=reason)
    assert m.validate_report_structure(r) is False
    row['artifact_sha256']='e'*64;assert m.validate_report_structure(r) is True
    row.update(status='UNKNOWN',reason='NO_EVIDENCE');assert m.validate_report_structure(r) is False

@pytest.mark.parametrize('mutator',[
    lambda r:r.update(extra='x'),lambda r:r.pop('v'),lambda r:r.update(gates=L(r['gates'])),
    lambda r:r.update(expected_identity=D(IDENT)),lambda r:r['gates'].reverse(),
    lambda r:r['gates'].pop(),lambda r:r['gates'][0].update(extra='x'),
    lambda r:r['gates'][0].update(status='READY',reason='NO_EVIDENCE'),
    lambda r:r['gates'][0].update(status='BLOCKED',reason='REPORTED_UNKNOWN')])
def test_validator_closed(mutator):
    r=assess();mutator(r);assert m.validate_report_structure(r) is False

def test_validator_cannot_establish_cause_or_assess_equivalence():
    r=assess();r['gates'][0].update(status='BLOCKED',reason='IDENTITY_MISMATCH',artifact_sha256='f'*64)
    assert m.validate_report_structure(r) is True  # No original records available.
    assert r!=assess();blocked(r)

@pytest.mark.parametrize('kind',['cycle','depth','nodes','bytes','unicodebytes','hugeint','subclass','surrogate','keytype'])
def test_pre_serialization_bounds(kind):
    if kind=='cycle':x=[];x.append(x)
    elif kind=='depth':x=[[[[[None]]]]]
    elif kind=='nodes':x={str(i):None for i in range(256)}  # keys count too
    elif kind=='bytes':x={'x':'a'*8193}
    elif kind=='unicodebytes':x={'x':'界'*3000}
    elif kind=='hugeint':x=1<<100000
    elif kind=='subclass':x=L()
    elif kind=='surrogate':x={'x':'\ud800'}
    else:x={1:'value'}
    with pytest.raises(ValueError,match='^(INVALID_INPUT|LIMIT_EXCEEDED)$'):m._bounded(x)
    assert m.validate_report_structure(x) is False

def test_bounds_exact_edges(monkeypatch):
    m._bounded({'a':None})  # root + key + value = 3
    monkeypatch.setattr(m,'MAX_NODES',3);m._bounded({'a':None})
    monkeypatch.setattr(m,'MAX_NODES',2)
    with pytest.raises(ValueError,match='^LIMIT_EXCEEDED$'):m._bounded({'a':None})

def test_byte_and_depth_edges(monkeypatch):
    # JSON string includes its two quotes.
    m._bounded('a'*8190)
    with pytest.raises(ValueError,match='^LIMIT_EXCEEDED$'):m._bounded('a'*8191)
    m._bounded([[[[None]]]])
    with pytest.raises(ValueError,match='^LIMIT_EXCEEDED$'):m._bounded([[[[[None]]]]])

def test_no_effect_import_surface():
    source=Path(m.__file__).read_text();tree=ast.parse(source)
    imports=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):imports += [a.name for a in node.names]
        elif isinstance(node,ast.ImportFrom):imports.append(node.module)
    assert set(imports)<={'json','re'}
    names={n.id for n in ast.walk(tree) if isinstance(n,ast.Name)}
    assert not names & {'open','exec','eval','__import__','input','print'}

def test_worker_original_negative():
    # Kept separate on disk by the driver. This test asserts corrected semantics.
    assert m.validate_report_structure(assess([rec()]))
    class DictSubclass(dict):pass
    with pytest.raises(ValueError,match='^INVALID_INPUT$'):assess(identity=DictSubclass(IDENT))
