"""Stage A offline proofs. No observed socket or provider eligibility."""
import ast
from dataclasses import FrozenInstanceError, replace
import hashlib
import importlib
import json
from pathlib import Path
import socket
import subprocess
import sys

import pytest

from engine.data import forex_public_catalog_receipt as c

EPOCH='1a'*16
SENTINEL='PRIVATE_CATALOG_SENTINEL_71f2'
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'engine/data/forex_public_catalog_receipt.py'


def row():
    return dict(exchange_is_open=1,is_trading_suspended=0,market='forex',pip_size=0.0001,
        subgroup='none',submarket='major_pairs',trade_count=12,underlying_symbol='frxEURUSD',
        underlying_symbol_name='EUR/USD',underlying_symbol_type='forex')


def envelope(rows=None):
    return dict(active_symbols=[row()] if rows is None else rows,
        echo_req=dict(active_symbols='full',req_id=1),msg_type='active_symbols',req_id=1)


def encoded(value=None):return json.dumps(envelope() if value is None else value,separators=(',',':')).encode()


def parse(raw=None,**kw):
    context=dict(clock_epoch=EPOCH,received_us=0,checked_us=0,receipt_utc_ms=1700000000000)
    context.update(kw)
    return c.parse_catalog_receipt(encoded() if raw is None else raw,**context)


def rejects(code,call):
    with pytest.raises(c.CatalogReceiptError) as error:call()
    assert str(error.value)==code and SENTINEL not in str(error.value)


def test_offline_immutable_complete_receipt_does_not_grant_authority():
    raw=encoded();evaluation=parse(raw);receipt=evaluation.receipt
    assert evaluation.status==c.WITHIN_WINDOW and len(evaluation.usable_pairs)==1
    assert receipt.payload_sha256==hashlib.sha256(raw).hexdigest()
    assert receipt.version==c.VERSION and receipt.schema_pin=='707875a0224442198f769e63ec1787f589450dfd'
    assert receipt.provenance=='OFFLINE_TEST_BYTES'
    for key in ('source_ttl_verified','account_eligibility_verified','contract_900s_verified',
            'execution_allowed','purchase_gate','live_ready','windows_validated','calibrated'):
        assert getattr(receipt,key) is False
    assert receipt.exposure=='UNKNOWN' and receipt.work_state=='WAITING_FOR_VERIFIED_INPUT'
    assert receipt.price_status==receipt.votes_status==receipt.settlement_status=='UNAVAILABLE'
    assert receipt.manifest.public_catalog_only is True
    assert receipt.manifest.account_eligibility_verified is receipt.manifest.execution_allowed is False
    for obj,key,value in [(receipt,'provenance','PUBLIC_SOCKET_RECEIPT'),(evaluation,'checked_us',10),
            (receipt.manifest.pairs[0],'symbol','evil')]:
        with pytest.raises(FrozenInstanceError):setattr(obj,key,value)
    with pytest.raises(TypeError):parse(provenance='PUBLIC_SOCKET_RECEIPT')
    # py3.13 mudou dataclasses.replace: campo init=False agora lanca
    # TypeError (ate 3.12 era ValueError). A validacao segue a mesma:
    # replace sobre flag verificada init=False TEM que falhar.
    with pytest.raises((TypeError,ValueError)):replace(receipt,source_ttl_verified=True)
    assert not hasattr(receipt,'raw_bytes')


@pytest.mark.parametrize('checked,status',[(0,c.WITHIN_WINDOW),(1,c.WITHIN_WINDOW),
    (60000000,c.WITHIN_WINDOW),(60000001,c.STALE),(900000000,c.STALE),(1800000000,c.STALE)])
def test_local_age_exact_boundaries_no_phase_authority(checked,status):
    evaluation=parse(checked_us=checked)
    assert evaluation.status==status
    assert bool(evaluation.usable_pairs)==(status==c.WITHIN_WINDOW)
    assert evaluation.receipt.source_ttl_verified is False
    assert not any(hasattr(evaluation.receipt,k) for k in ('final','rollover','intent','buy','analysis_complete'))


def test_stale_then_backwards_cannot_resurrect_and_chain_preserved():
    first=parse();expired=c.recheck_catalog_receipt(first,clock_epoch=EPOCH,checked_us=60000001)
    assert expired.status==c.STALE and expired.usable_pairs==()
    rejects('CATALOG_CLOCK_INVALID',lambda:c.recheck_catalog_receipt(expired,clock_epoch=EPOCH,checked_us=1))
    same=c.recheck_catalog_receipt(expired,clock_epoch=EPOCH,checked_us=60000001)
    later=c.recheck_catalog_receipt(same,clock_epoch=EPOCH,checked_us=900000000)
    assert same.receipt is later.receipt is first.receipt
    assert later.receipt.received_us==0 and first.checked_us==0 and later.status==c.STALE
    assert later.receipt.receipt_utc_ms==1700000000000


@pytest.mark.parametrize('delta',[-1000000000000,0,1000000000000])
def test_wallclock_cannot_renew_receipt(delta):
    evaluation=parse(checked_us=60000001,receipt_utc_ms=1700000000000+delta)
    assert evaluation.status==c.STALE
    assert c.recheck_catalog_receipt(evaluation,clock_epoch=EPOCH,checked_us=60000002).status==c.STALE


class IntChild(int):pass
@pytest.mark.parametrize('key,bad',[('clock_epoch',''),('clock_epoch','A'*32),('clock_epoch','1'*31),
    ('clock_epoch',None),('received_us',True),('checked_us',False),('checked_us',-1),
    ('checked_us',2**53+1),('received_us',1.0),('checked_us','1'),('checked_us',IntChild(1)),
    ('receipt_utc_ms',0),('receipt_utc_ms',True),('receipt_utc_ms',float('nan'))])
def test_exact_clock_context_rejection(key,bad):
    rejects('CATALOG_CLOCK_INVALID',lambda:parse(**{key:bad}))


@pytest.mark.parametrize('epoch',['2b'*16,'BAD',None])
def test_restart_or_invalid_epoch_rejects(epoch):
    rejects('CATALOG_EPOCH_MISMATCH',lambda:c.recheck_catalog_receipt(parse(),clock_epoch=epoch,checked_us=1))


@pytest.mark.parametrize('bad',[True,-1,'1',1.0,IntChild(1),2**53+1])
def test_recheck_bad_exact_clock_types(bad):
    rejects('CATALOG_CLOCK_INVALID',lambda:c.recheck_catalog_receipt(parse(),clock_epoch=EPOCH,checked_us=bad))


def test_recheck_requires_prior_evaluation_not_receipt_and_inconsistent_context_rejected():
    original=parse()
    for invalid in [None,original.receipt,replace(original,status=c.STALE),replace(original,checked_us=-1)]:
        rejects('CATALOG_CLOCK_INVALID',lambda:c.recheck_catalog_receipt(invalid,clock_epoch=EPOCH,checked_us=1))
    rejects('CATALOG_CLOCK_INVALID',lambda:parse(received_us=1,checked_us=0))


@pytest.mark.parametrize('raw,code',[(b'','CATALOG_BOUNDS'),(b'x'*262145,'CATALOG_BOUNDS'),
    ('{}','CATALOG_INVALID_BYTES'),(bytearray(b'{}'),'CATALOG_INVALID_BYTES'),
    (b'\xff','CATALOG_INVALID_BYTES'),(b'{','CATALOG_INVALID_JSON'),(b'NaN','CATALOG_INVALID_JSON'),
    (b'Infinity','CATALOG_INVALID_JSON'),(b'-Infinity','CATALOG_INVALID_JSON'),
    (b'1e9999','CATALOG_INVALID_JSON'),(b'9007199254740993','CATALOG_INVALID_JSON'),
    (b'{"a":1,"a":2}','CATALOG_INVALID_JSON'),(b'"\\ud800"','CATALOG_INVALID_JSON'),
    (b'[]','CATALOG_ENVELOPE_MISMATCH'),(b'null','CATALOG_ENVELOPE_MISMATCH')])
def test_raw_json_failclosed_fixed_codes(raw,code):rejects(code,lambda:parse(raw))


@pytest.mark.parametrize('change',[
    lambda v:v.update(req_id=True),lambda v:v.update(req_id=2),lambda v:v.pop('req_id'),
    lambda v:v.update(msg_type='ticks'),lambda v:v.update(error={'message':SENTINEL}),
    lambda v:v.update(subscription={}),lambda v:v.update(active_symbols={}),
    lambda v:v.update(echo_req={'active_symbols':'brief','req_id':1}),
    lambda v:v.update(echo_req={'active_symbols':'full','req_id':True}),
    lambda v:v.update(echo_req={'active_symbols':'full','req_id':1,'passthrough':{}}),
    lambda v:v.update(echo_req=None),lambda v:v.pop('active_symbols')])
def test_exact_envelope_correlated_request(change):
    value=envelope();change(value)
    rejects('CATALOG_ENVELOPE_MISMATCH',lambda:parse(encoded(value)))


def test_duplicate_key_nested_rejected_before_manifest():
    raw=encoded().replace(b'"req_id":1}',b'"req_id":1,"req_id":1}',1)
    rejects('CATALOG_INVALID_JSON',lambda:parse(raw))


@pytest.mark.parametrize('field,value',[('subgroup','major_pairs'),('pip_size',1),
    ('underlying_symbol_name','ZZZ/USD'),('trade_count',True),('market',None),
    ('underlying_symbol','frxGBPUSD'),('unexpected',SENTINEL)])
def test_local_forex_profile_is_stricter_without_normalization(field,value):
    rows=[row(),row()];rows[1][field]=value
    rejects('CATALOG_PROFILE_UNSUPPORTED',lambda:parse(encoded(envelope(rows))))


def test_nonforex_classification_is_not_integral_s8_validation():
    rows=[{'market':'synthetic_index'},row()]
    result=parse(encoded(envelope(rows)))
    assert result.receipt.manifest.filtered_nonforex==1 and len(result.usable_pairs)==1
    assert result.usable_pairs[0].symbol=='frxEURUSD'
    for rows in ([],[{'market':'synthetic_index'}]):
        rejects('CATALOG_EMPTY',lambda:parse(encoded(envelope(rows))))
    rejects('CATALOG_PROFILE_UNSUPPORTED',lambda:parse(encoded(envelope([{'market':True},row()]))))


@pytest.mark.parametrize('open_flag,suspended',[(0,0),(1,1),(0,1)])
def test_open_suspended_flags_preserved_without_grants(open_flag,suspended):
    value=row();value.update(exchange_is_open=open_flag,is_trading_suspended=suspended)
    result=parse(encoded(envelope([value])))
    assert result.usable_pairs[0].exchange_is_open==open_flag
    assert result.usable_pairs[0].is_trading_suspended==suspended
    assert result.receipt.contract_900s_verified is False


def test_byte_boundary_exact_and_string_escaped_brackets_do_not_count_as_depth():
    value=envelope([row(),{'market':'nonforex','unvalidated':SENTINEL+' [{}] " \\ '*30}])
    raw=encoded(value)
    assert parse(raw).receipt.manifest.filtered_nonforex==1
    padded=raw+b' '*(c.MAX_BYTES-len(raw))
    assert len(padded)==c.MAX_BYTES and parse(padded).status==c.WITHIN_WINDOW
    rejects('CATALOG_BOUNDS',lambda:parse(padded+b' '))


def test_depth_and_node_caps_applied_before_using_profile():
    for count in (9,5000):
        rejects('CATALOG_BOUNDS',lambda:parse(b'['*count+b'0'+b']'*count))
    raw=encoded(envelope([row()]+[{'market':'x'}]*7000))
    assert len(raw)<c.MAX_BYTES
    rejects('CATALOG_BOUNDS',lambda:parse(raw))
    nested=0
    for _ in range(5):nested=[nested]
    value=envelope([row(),{'market':'x','extra':nested}])
    assert parse(encoded(value)).receipt.manifest.filtered_nonforex==1
    value['active_symbols'][1]['extra']=[nested]
    rejects('CATALOG_BOUNDS',lambda:parse(encoded(value)))


def test_no_essential_asserts_and_import_surface():
    tree=ast.parse(SOURCE.read_text())
    assert not any(isinstance(n,ast.Assert) for n in ast.walk(tree))
    imports=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):imports.extend(a.name for a in node.names)
        elif isinstance(node,ast.ImportFrom):imports.append(node.module)
    assert set(imports)<=set(sys.stdlib_module_names)|{'engine.data.forex_universe_contract'}


@pytest.mark.parametrize('optimized',[False,True])
def test_subprocess_import_inert_socketblocked_and_optimized_errors(optimized,tmp_path):
    script=r'''
import socket,sys,pathlib
before=set(pathlib.Path(sys.argv[1]).iterdir())
def denied(*a,**kw):raise RuntimeError('forbidden effect')
for key in ('socket','create_connection','getaddrinfo'):setattr(socket,key,denied)
from engine.data import forex_public_catalog_receipt as c
if before!=set(pathlib.Path(sys.argv[1]).iterdir()):raise SystemExit(3)
if any(x.startswith(('engine.execution','engine.application','engine.agents','engine.config','portable','requests','httpx','websockets')) for x in sys.modules):raise SystemExit(4)
try:c.parse_catalog_receipt(b'{}',clock_epoch='1a'*16,received_us=0,checked_us=True,receipt_utc_ms=1)
except c.CatalogReceiptError as e:
 if str(e)!='CATALOG_CLOCK_INVALID':raise SystemExit(5)
else:raise SystemExit(6)
'''
    result=subprocess.run([sys.executable,'-B']+(['-O'] if optimized else [])+['-c',script,str(tmp_path)],
        cwd=ROOT,text=True,capture_output=True,timeout=15)
    assert (result.returncode,result.stdout,result.stderr)==(0,'','')


def test_original_objects_cannot_alias_frozen_snapshot():
    value=envelope();raw=encoded(value);result=parse(raw)
    value['active_symbols'][0]['underlying_symbol']='changed'
    value['active_symbols'].clear()
    assert result.usable_pairs[0].symbol=='frxEURUSD'
    assert result.receipt.payload_sha256==hashlib.sha256(raw).hexdigest()


def test_regression_from_inside_window_also_rejected():
    current=parse(received_us=50,checked_us=100)
    rejects('CATALOG_CLOCK_INVALID',lambda:c.recheck_catalog_receipt(current,clock_epoch=EPOCH,checked_us=99))
    assert c.recheck_catalog_receipt(current,clock_epoch=EPOCH,checked_us=100).checked_us==100


def test_stale_zero_baseline_canary_without_original_helpers():
    from engine.data.forex_public_catalog_receipt import parse_catalog_receipt,recheck_catalog_receipt,CatalogReceiptError
    zero=parse_catalog_receipt(encoded(),clock_epoch=EPOCH,received_us=0,checked_us=60000001,receipt_utc_ms=1)
    assert zero.status=='CATALOG_STALE'
    try:recheck_catalog_receipt(zero,clock_epoch=EPOCH,checked_us=1)
    except CatalogReceiptError as error:assert str(error)=='CATALOG_CLOCK_INVALID'
    else:pytest.fail('regressed checked_us resurrected a stale catalog')
