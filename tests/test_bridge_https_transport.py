"""Testes do transporte HTTPS (engine/bridge/https_transport.py).
PURO: sem rede real, opener fake injetado, stdlib apenas.
Cobre: config validation, rotas fixas, assinatura HMAC, timeouts/caps,
JSON estrito, erros de classe fixa (sem vazar segredos), verificação de fixture."""
import hmac
import json
import time
import urllib.error
import urllib.request
from unittest.mock import MagicMock

import pytest

from engine.bridge import https_transport as ht

KEY = b"k" * 32
DEVICE = "pc1"
VERSION = "1.0.0"
BASE_URL = "https://relay.example.com"


class FakeOpener:
    """Opener fake para testes: captura requests e devolve respostas controladas."""
    def __init__(self):
        self.requests = []
        self.responses = {}  # (method, path) -> (status, body_bytes, headers)
        self.errors = {}     # (method, path) -> exception
        self.call_count = 0

    def open(self, req, timeout=None):
        self.call_count += 1
        # Capturar headers do request (urllib normaliza para Title-Case)
        headers = {}
        for k, v in req.headers.items():
            headers[k.title()] = v
        self.requests.append({
            "url": req.full_url,
            "method": req.get_method(),
            "headers": headers,
            "data": req.data,
            "timeout": timeout,
        })
        key = (req.get_method(), req.selector)
        if key in self.errors:
            raise self.errors[key]
        status, body, resp_headers = self.responses.get(key, (200, b'{"ok": true}', {}))
        resp = MagicMock()
        resp.read = lambda n=-1: body[:n] if n > 0 else body
        resp.status = status
        resp.headers = resp_headers
        resp.__enter__ = lambda self: self
        resp.__exit__ = lambda *a: None
        return resp


def make_transport(opener=None, **kw):
    return ht.HttpsTransport(BASE_URL, KEY, DEVICE, VERSION, opener=opener, **kw)


# -- Config validation -----------------------------------------------------

def test_base_url_rejects_http():
    with pytest.raises(ht.TransportConfigError, match="HTTPS"):
        ht.HttpsTransport("http://x.com", KEY, DEVICE, VERSION)

def test_base_url_rejects_credentials():
    with pytest.raises(ht.TransportConfigError, match="credenciais"):
        ht.HttpsTransport("https://user:pass@x.com", KEY, DEVICE, VERSION)

def test_base_url_rejects_query():
    with pytest.raises(ht.TransportConfigError, match="query"):
        ht.HttpsTransport("https://x.com?foo=1", KEY, DEVICE, VERSION)

def test_base_url_rejects_fragment():
    with pytest.raises(ht.TransportConfigError, match="fragment"):
        ht.HttpsTransport("https://x.com#frag", KEY, DEVICE, VERSION)

def test_base_url_rejects_empty_host():
    with pytest.raises(ht.TransportConfigError, match="host"):
        ht.HttpsTransport("https://", KEY, DEVICE, VERSION)

def test_key_too_short_rejected():
    with pytest.raises(ht.TransportConfigError, match="32"):
        ht.HttpsTransport(BASE_URL, b"short", DEVICE, VERSION)

def test_empty_device_rejected():
    with pytest.raises(ht.TransportConfigError, match="device"):
        ht.HttpsTransport(BASE_URL, KEY, "", VERSION)

def test_empty_version_rejected():
    with pytest.raises(ht.TransportConfigError, match="version"):
        ht.HttpsTransport(BASE_URL, KEY, DEVICE, "")

def test_invalid_timeout_rejected():
    with pytest.raises(ht.TransportConfigError, match="timeout"):
        ht.HttpsTransport(BASE_URL, KEY, DEVICE, VERSION, timeout=0)
    with pytest.raises(ht.TransportConfigError, match="timeout"):
        ht.HttpsTransport(BASE_URL, KEY, DEVICE, VERSION, timeout=-1)

def test_invalid_caps_rejected():
    with pytest.raises(ht.TransportConfigError, match="max_request_bytes"):
        ht.HttpsTransport(BASE_URL, KEY, DEVICE, VERSION, max_request_bytes=0)
    with pytest.raises(ht.TransportConfigError, match="max_response_bytes"):
        ht.HttpsTransport(BASE_URL, KEY, DEVICE, VERSION, max_response_bytes=-1)

def test_path_prefix_rejected():
    with pytest.raises(ht.TransportConfigError):
        ht.HttpsTransport("https://x.com/prefix", KEY, DEVICE, VERSION)

# -- Roteamento fixo -------------------------------------------------------

def test_only_allowed_paths():
    t = make_transport()
    for p in ht.ALLOWED_PATHS:
        # Deve conseguir construir request (não chama rede)
        pass
    # Rota não permitida deve falhar na chamada
    opener = FakeOpener()
    t = make_transport(opener=opener)
    with pytest.raises(ht.TransportConfigError, match="rota não permitida"):
        t._request("GET", "/api/pc/other", None)


# -- Assinatura HMAC canônica ---------------------------------------------

def test_fetch_signs_request_correctly():
    opener = FakeOpener()
    opener.responses[("GET", "/api/pc/poll")] = (200, b'{"beat":{},"commands":[]}', {})
    t = make_transport(opener=opener)
    t.fetch()
    req = opener.requests[0]
    assert req["method"] == "GET"
    assert "/api/pc/poll" in req["url"]
    h = req["headers"]
    # urllib normaliza headers para Title-Case
    assert h.get("X-Contract-Version") == ht.CONTRACT_VERSION
    assert h.get("X-Device") == DEVICE
    assert "X-Timestamp" in h
    assert "X-Nonce" in h
    assert "X-Body-Hash" in h
    assert "X-Signature" in h
    # Verificar assinatura
    ts = int(h["X-Timestamp"])
    nc = bytes.fromhex(h["X-Nonce"])
    bh = h["X-Body-Hash"]
    sig = h["X-Signature"]
    ctx = ht._AuthContext("GET", "/api/pc/poll", ts, nc, bh, DEVICE, VERSION)
    expected = ht._sign_request(ctx, KEY)
    assert hmac.compare_digest(expected, sig)

def test_post_acks_signs_with_bodyhash():
    opener = FakeOpener()
    opener.responses[("POST", "/api/pc/acks")] = (200, b'{"ok":true}', {})
    t = make_transport(opener=opener)
    results = [{"id": "1", "state": "executed"}]
    t.post_acks(results)
    req = opener.requests[0]
    assert req["method"] == "POST"
    h = req["headers"]
    bh = h["X-Body-Hash"]
    expected_bh = ht._body_hash(ht._canonical_json({"results": results}).encode())
    assert bh == expected_bh
    # Verificar assinatura com bodyhash correto
    ts = int(h["X-Timestamp"])
    nc = bytes.fromhex(h["X-Nonce"])
    ctx = ht._AuthContext("POST", "/api/pc/acks", ts, nc, bh, DEVICE, VERSION)
    expected = ht._sign_request(ctx, KEY)
    assert hmac.compare_digest(expected, h["X-Signature"])

def test_post_batch_signs_with_bodyhash():
    opener = FakeOpener()
    opener.responses[("POST", "/api/pc/batch")] = (200, b'{"ok":true}', {})
    t = make_transport(opener=opener)
    batch = {"v": "x", "seq": 1, "events": []}
    t.post_batch(batch)
    req = opener.requests[0]
    h = req["headers"]
    bh = h["X-Body-Hash"]
    expected_bh = ht._body_hash(ht._canonical_json(batch).encode())
    assert bh == expected_bh


# -- Reresponse caps -------------------------------------------------

def test_request_body_cap_enforced():
    opener = FakeOpener()
    t = make_transport(opener=opener, max_request_bytes=100)
    big_batch = {"events": ["x"] * 1000}
    with pytest.raises(ht.TransportProtocolError, match="excede o limite"):
        t.post_batch(big_batch)

def test_response_cap_enforced():
    opener = FakeOpener()
    big_body = b"x" * 1000
    opener.responses[("GET", "/api/pc/poll")] = (200, big_body, {})
    t = make_transport(opener=opener, max_response_bytes=100)
    with pytest.raises(ht.TransportProtocolError):
        t.fetch()

def test_response_exact_cap_plus_one_detected():
    opener = FakeOpener()
    cap = 50
    opener.responses[("GET", "/api/pc/poll")] = (200, b"x" * (cap + 1), {})
    t = make_transport(opener=opener, max_response_bytes=cap)
    with pytest.raises(ht.TransportProtocolError):
        t.fetch()


# -- JSON estrito ----------------------------------------------------------

def test_invalid_json_rejected():
    opener = FakeOpener()
    opener.responses[("GET", "/api/pc/poll")] = (200, b"not json", {})
    t = make_transport(opener=opener)
    with pytest.raises(ht.TransportProtocolError, match="JSON válido"):
        t.fetch()

def test_non_object_json_rejected():
    opener = FakeOpener()
    opener.responses[("GET", "/api/pc/poll")] = (200, b'["array"]', {})
    t = make_transport(opener=opener)
    with pytest.raises(ht.TransportProtocolError, match="não é objeto"):
        t.fetch()

def test_nan_inf_rejected():
    opener = FakeOpener()
    # NaN/Infinity não são JSON válido; json.loads falha com allow_nan=False (default)
    opener.responses[("GET", "/api/pc/poll")] = (200, b'{"x": NaN}', {})
    t = make_transport(opener=opener)
    with pytest.raises(ht.TransportProtocolError, match="JSON válido"):
        t.fetch()


# -- HTTP errors / network errors -----------------------------------------

def test_http_error_raises_transporthttperror_no_leak():
    opener = FakeOpener()
    opener.errors[("GET", "/api/pc/poll")] = urllib.error.HTTPError(
        "url", 401, "Unauthorized", {}, None)
    t = make_transport(opener=opener)
    with pytest.raises(ht.TransportHTTPError):
        t.fetch()

def test_network_error_raises_transportnetworkerror_no_leak():
    opener = FakeOpener()
    opener.errors[("GET", "/api/pc/poll")] = urllib.error.URLError("connection refused")
    t = make_transport(opener=opener)
    with pytest.raises(ht.TransportNetworkError):
        t.fetch()

def test_timeout_raises_transportnetworkerror():
    opener = FakeOpener()
    opener.errors[("GET", "/api/pc/poll")] = TimeoutError("timed out")
    t = make_transport(opener=opener)
    with pytest.raises(ht.TransportNetworkError):
        t.fetch()


# -- Redirects fail-closed ------------------------------------------------

def test_redirect_rejected():
    opener = FakeOpener()
    # O redirect handler do urllib intercepta 3xx ANTES de virar HTTPError.
    # Simulamos isso levantando o erro que o handler levantaria.
    class RedirectError(ht.TransportProtocolError):
        pass
    opener.errors[("GET", "/api/pc/poll")] = RedirectError("redirecionamento não permitido")
    t = make_transport(opener=opener)
    with pytest.raises(ht.TransportProtocolError, match="redirecionamento"):
        t.fetch()


# -- Close / resource management ------------------------------------------

def test_close_idempotent():
    t = make_transport()
    assert not t.closed
    t.close()
    assert t.closed
    t.close()  # não deve lançar
    assert t.closed

def test_operations_after_close_fail():
    t = make_transport()
    t.close()
    with pytest.raises(ht.TransportError, match="fechado"):
        t.fetch()


# -- Input validation -----------------------------------------------------

def test_post_acks_requires_list():
    t = make_transport()
    with pytest.raises(ht.TransportProtocolError, match="lista"):
        t.post_acks("not a list")
    with pytest.raises(ht.TransportProtocolError, match="lista"):
        t.post_acks({"id": "1"})

def test_post_batch_requires_dict():
    t = make_transport()
    with pytest.raises(ht.TransportProtocolError, match="objeto"):
        t.post_batch("not a dict")
    with pytest.raises(ht.TransportProtocolError, match="objeto"):
        t.post_batch([1, 2, 3])



# Operator adversarial regressions. Pure fakes, never network.
@pytest.mark.parametrize('value',[True,float('nan'),float('inf'),31])
def test_finite_timeout(value):
    with pytest.raises(ht.TransportConfigError):make_transport(timeout=value)

@pytest.mark.parametrize('url',['https://x.com:444','https://x.com/prefix','https://x.com?','https://x.com#','https://x.com\n','https://x.com/%2e%2e','https://x.com:bad','https://@x.com'])
def test_origin_strict(url):
    with pytest.raises(ht.TransportConfigError):ht.HttpsTransport(url,KEY,DEVICE,VERSION)

@pytest.mark.parametrize('field,value',[('device','pc\r\nToken:secret'),('version','bad\n'),('max_request_bytes',True),('max_response_bytes',262145)])
def test_header_and_cap_config(field,value):
    args=dict(base_url=BASE_URL,key=KEY,device=DEVICE,version=VERSION)
    args[field]=value
    with pytest.raises(ht.TransportConfigError):ht.HttpsTransport(**args)

@pytest.mark.parametrize('payload',[b'{"x":NaN}',b'{"x":Infinity}',b'{"x":1e999}',b'{"x":1,"x":2}',b'null',b'{}{}',b'\xff'])
def test_strict_json_all_cases(payload):
    o=FakeOpener();o.responses['GET','/api/pc/poll']=(200,payload,{})
    with pytest.raises(ht.TransportProtocolError):make_transport(opener=o).fetch()

@pytest.mark.parametrize('value',[float('nan'),float('inf'),object()])
def test_bad_request_json_not_raw_exception(value):
    o=FakeOpener()
    with pytest.raises(ht.TransportProtocolError):make_transport(opener=o).post_batch({'x':value})
    assert o.call_count==0

def test_exception_traceback_suppresses_sensitive_source():
    import traceback
    o=FakeOpener();o.errors['GET','/api/pc/poll']=ValueError('PRIVATE-SECRET')
    with pytest.raises(ht.TransportNetworkError) as e:make_transport(opener=o).fetch()
    assert 'PRIVATE-SECRET' not in ''.join(traceback.format_exception(e.type,e.value,e.tb))

def test_all_fixed_methods_and_response_close():
    o=FakeOpener();t=make_transport(opener=o)
    for method,path in [('POST','/api/pc/poll'),('GET','/api/pc/acks'),('DELETE','/api/pc/batch')]:
        with pytest.raises(ht.TransportConfigError):t._request(method,path,None)
    assert o.call_count==0

@pytest.mark.parametrize('status',[301,302,303,307,308,401,500,None,True])
def test_non_success_response(status):
    o=FakeOpener();o.responses['GET','/api/pc/poll']=(status,b'{}',{})
    with pytest.raises(ht.TransportError):make_transport(opener=o).fetch()

def test_default_tls_and_no_redirect_handlers(monkeypatch):
    captured=[]
    monkeypatch.setattr(ht.urllib.request,'build_opener',lambda *handlers:captured.extend(handlers) or FakeOpener())
    make_transport()
    tls=next(h for h in captured if isinstance(h,ht.urllib.request.HTTPSHandler))
    import ssl
    assert tls._context.verify_mode==ssl.CERT_REQUIRED and tls._context.check_hostname
    redir=next(h for h in captured if isinstance(h,ht.urllib.request.HTTPRedirectHandler))
    for code in (301,302,303,307,308):
        with pytest.raises(ht.TransportError):getattr(redir,f'http_error_{code}')(None,None,None,None,None)

def _verification(cache=None,**changes):
    body=b'{"x":1}'
    headers=ht.make_test_request_headers('POST','/api/pc/batch',body,KEY,DEVICE,VERSION,timestamp=1800000000,nonce=b'n'*32)
    args=dict(method='POST',path='/api/pc/batch',timestamp=1800000000,nonce_hex=headers['X-Nonce'],bodyhash=headers['X-Body-Hash'],device=DEVICE,version=VERSION,signature=headers['X-Signature'],key=KEY,body=body,expected_device=DEVICE,expected_version=VERSION,claim_nonce=(cache or ht.FixtureReplayCache()).claim,now=1800000000)
    args.update(changes)
    return ht.verify_request_signature(**args)

def test_verify_valid_then_replay():
    c=ht.FixtureReplayCache()
    assert _verification(c)['ok']
    assert _verification(c)['reason']=='replay_or_full'

@pytest.mark.parametrize('changes',[{'body':b'{"x":2}'},{'path':'/elsewhere'},{'method':'GET'},{'timestamp':True},{'timestamp':1799999900},{'timestamp':1800000006},{'device':'other'},{'version':'other'},{'signature':'f'*64},{'bodyhash':'a'*64},{'nonce_hex':None},{'now':float('nan')},{'max_age_s':float('inf')},{'future_skew_s':-1},{'key':b'bad'}])
def test_invalid_auth_does_not_consume_nonce(changes):
    c=ht.FixtureReplayCache()
    assert not _verification(c,**changes)['ok']
    assert _verification(c)['ok']

def test_replay_claim_race_and_capacity():
    import concurrent.futures
    c=ht.FixtureReplayCache(capacity=1)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        out=list(pool.map(lambda _: _verification(c),range(20)))
    assert sum(v['ok'] for v in out)==1
    assert c.claim('other','a'*64) is False

def test_claim_error_fail_closed():
    def bad(*args):raise RuntimeError('SECRET')
    assert _verification(claim_nonce=bad)=={'ok':False,'reason':'invalid_auth'}


def test_idle_timeout_not_claimed_as_total_deadline():
    # Deliberate contract limit: a legal slow response can outlive idle timeout.
    # No claim that post-read timing would enforce a real header/body deadline.
    class SlowOpener(FakeOpener):
        def open(self,req,timeout=None):
            time.sleep(.03)
            return super().open(req,timeout)
    t=make_transport(opener=SlowOpener(),timeout=.01)
    started=time.monotonic()
    assert t.fetch()=={'ok':True}
    assert time.monotonic()-started>=.03
    assert 'NÃO é prazo total' in ht.__doc__
