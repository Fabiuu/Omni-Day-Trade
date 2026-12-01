"""Safe HTTP handshake diagnostics, no live network."""
import asyncio
from types import SimpleNamespace
import pytest
from websockets.exceptions import InvalidStatus
from engine.relay import public_capture as pc

@pytest.mark.parametrize('status',[400,403,407,520,101])
def test_status_only_no_untrusted_text(monkeypatch,status):
    response=SimpleNamespace(status_code=status,reason_phrase='SECRET_REASON',headers={'Authorization':'SECRET_HEADER'},body=b'SECRET_BODY')
    # InvalidStatus string construction reads reason_phrase; never echo it.
    error=InvalidStatus(response)
    calls=[]
    async def fail(config):
        calls.append(config)
        raise error
    monkeypatch.setattr(pc,'_collect_candles_raw_inner',fail)
    with pytest.raises(pc.NetworkError) as caught:asyncio.run(pc._collect_candles_raw(pc.CaptureConfig()))
    text=str(caught.value)
    assert f'HTTP {status}' in text and 'ws.derivws.com' in text and 'app_id 1089' in text
    assert 'SECRET' not in text and len(calls)==1
    assert caught.value.__cause__ is error

@pytest.mark.parametrize('status',[None,True,'403',99,600])
def test_invalid_status_not_echoed(monkeypatch,status):
    # Construct safely without letting an artificial object's __str__ choose output.
    error=InvalidStatus.__new__(InvalidStatus)
    error.response=SimpleNamespace(status_code=status)
    async def fail(config):raise error
    monkeypatch.setattr(pc,'_collect_candles_raw_inner',fail)
    with pytest.raises(pc.NetworkError) as caught:asyncio.run(pc._collect_candles_raw(pc.CaptureConfig(ws_url='wss://PRIVATE/token=SECRET')))
    assert str(caught.value)=='Erro de rede: InvalidStatus'


def test_other_network_message_stays_private(monkeypatch):
    async def fail(config):raise OSError('SECRET_PROXY_URL')
    monkeypatch.setattr(pc,'_collect_candles_raw_inner',fail)
    with pytest.raises(pc.NetworkError,match='^Erro de rede: OSError$'):asyncio.run(pc._collect_candles_raw(pc.CaptureConfig()))


def test_existing_public_error_unchanged(monkeypatch):
    error=pc.ValidationError('validation')
    async def fail(config):raise error
    monkeypatch.setattr(pc,'_collect_candles_raw_inner',fail)
    with pytest.raises(pc.ValidationError) as caught:asyncio.run(pc._collect_candles_raw(pc.CaptureConfig()))
    assert caught.value is error
