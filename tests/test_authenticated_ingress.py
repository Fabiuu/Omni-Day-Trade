"""Signer-compatible local adapter, not an HTTP server or domain authorization."""
import json
import pytest
from engine.bridge import authenticated_ingress as a
from engine.bridge.https_transport import make_test_request_headers,CONTRACT_VERSION
from engine.bridge.nonce_store import NonceStore,NONCE_STORE_DB_NAME
KEY=b'private-key'*4
NOW=1800000000
@pytest.fixture
def store(tmp_path):
    s=NonceStore(tmp_path/NONCE_STORE_DB_NAME,capacity=100)
    yield s
    s.close()
def request(store,body=b'{"x":1}',method='POST',path='/api/pc/batch',version='1.2.3',**changes):
    h=make_test_request_headers(method,path,body,KEY,'pc1',version,timestamp=NOW,nonce=b'n'*32)
    kw=dict(method=method,path=path,body=body,headers=h,key=KEY,expected_device='pc1',expected_version=version,nonce_store=store,now=NOW)
    kw.update(changes);return kw

def test_wire_protocol_header_distinct_from_signed_app_version(store):
    kw=request(store)
    assert kw['headers']['X-Contract-Version']==CONTRACT_VERSION
    assert kw['expected_version']=='1.2.3'
    result=a.verify_inbound_request(**kw)
    assert result.payload['x']==1 and store.count==1
    assert 'private-key' not in repr(result) and 'payload' not in repr(result)
    with pytest.raises(a.IngressReplayError): a.verify_inbound_request(**kw)

def test_poll(store):
    assert a.verify_inbound_request(**request(store,body=b'',method='GET',path='/api/pc/poll')).payload is None

def test_restart_replay(store):
    kw=request(store);a.verify_inbound_request(**kw)
    path=store._db_path;store.close()
    new=NonceStore(path,capacity=100)
    try:
        kw['nonce_store']=new
        with pytest.raises(a.IngressReplayError): a.verify_inbound_request(**kw)
    finally: new.close()

@pytest.mark.parametrize('field,value',[('expected_version','wrong'),('expected_device','pc2'),('key',b'other-key'*4),('body',b'{"x":2}'),('now',NOW+61)])
def test_auth_mutation_no_claim(store,field,value):
    kw=request(store);kw[field]=value
    with pytest.raises(a.IngressAuthError): a.verify_inbound_request(**kw)
    assert store.count==0

@pytest.mark.parametrize('name,value',[('X-Nonce','z'*64),('X-Signature','0'*64),('X-Body-Hash','f'*64),('X-Device','pc2'),('X-Contract-Version','wrong')])
def test_header_mutation(store,name,value):
    kw=request(store);kw['headers'][name]=value
    with pytest.raises(a.IngressAuthError): a.verify_inbound_request(**kw)
    assert store.count==0

@pytest.mark.parametrize('ts',['01','0','-1','1.5','True','1\n','9'*17,''])
def test_timestamp_strict(store,ts):
    kw=request(store);kw['headers']['X-Timestamp']=ts
    with pytest.raises(a.IngressError): a.verify_inbound_request(**kw)
    assert store.count==0

@pytest.mark.parametrize('body',[b'',b'[]',b'null',b'{"x":1,"x":2}',b'{"x":NaN}',b'{"x":1e999}',b'\xff', b'{"x":'+b'['*12+b'0'+b']'*12+b'}',json.dumps({'x':list(range(10001))}).encode()])
def test_invalid_json_no_claim(store,body):
    with pytest.raises(a.IngressProtocolError): a.verify_inbound_request(**request(store,body=body))
    assert store.count==0

def test_duplicate_raw_headers(store):
    kw=request(store);kw['headers']=list(kw['headers'].items())+[('x-nonce','a'*64)]
    with pytest.raises(a.IngressProtocolError,match='duplicate_header'): a.verify_inbound_request(**kw)
    assert store.count==0

def test_unknowncritical_and_controlheaders(store):
    for name,value in [('X-Unknown','x'),('bad header','x'),('Other','x\r\ny')]:
        kw=request(store);kw['headers'][name]=value
        with pytest.raises(a.IngressProtocolError): a.verify_inbound_request(**kw)
    assert store.count==0

def test_recursive_payload_immutable(store):
    kw=request(store,body=b'{"list":[{"value":1}]}')
    result=a.verify_inbound_request(**kw)
    with pytest.raises(TypeError): result.payload['list'][0]['value']=2
    assert type(result.payload['list']) is tuple

@pytest.mark.parametrize('field,value',[('now',True),('now',float('nan')),('now',-1),('max_age_s',61),('future_skew_s',6),('expected_version','bad version!'),('key',b'bad'),('nonce_store',lambda *a:True)])
def test_invalid_trusted_config(store,field,value):
    kw=request(store);kw[field]=value
    with pytest.raises(a.IngressConfigError): a.verify_inbound_request(**kw)
    assert store.count==0

def test_closed_store_fail_closed(store):
    kw=request(store);store.close()
    with pytest.raises(a.IngressAuthError): a.verify_inbound_request(**kw)

def test_valid_object_is_not_domain_command_authorization(store):
    kw=request(store,body=b'{"command":"REAL_BUY","amount":100000}')
    result=a.verify_inbound_request(**kw)
    assert result.payload['command']=='REAL_BUY'  # authenticated data ONLY
    assert not hasattr(result,'execute') and not hasattr(result,'authorized')
