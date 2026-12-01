import asyncio
import pytest
from engine.data import deriv_demo_readonly as mod
from test_deriv_new_demo_readonly import Harness


@pytest.mark.asyncio
async def test_receipt_is_opaque_single_use_same_session_and_hmac_scope():
    h=Harness();s=h.adapter();await s.connect_and_verify()
    try:
        handle=await s._prepare_reservation_quote(symbol='frxEURUSD',direction='CALL')
        assert type(handle) is object and 'private-proposal' not in repr(handle)
        captured=[]
        def reserve(pid,scopes):captured.append((pid,scopes));return 'local-reservation'
        assert s._consume_reservation_quote(handle,symbol='frxEURUSD',direction='CALL',local_key=b'x'*32,reserve=reserve)=='local-reservation'
        assert captured[0][0]=='private-proposal'
        assert len(set(captured[0][1].values()))==3
        assert all('DOT_FIXTURE' not in x and x.startswith('dot-') for x in captured[0][1].values())
        with pytest.raises(Exception):
            s._consume_reservation_quote(handle,symbol='frxEURUSD',direction='CALL',local_key=b'x'*32,reserve=reserve)
        assert len(captured)==1
        assert all('buy' not in r for r in h.sockets[0].sent)
    finally:await s.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('change',['stop','reconnect','other_session','other_handle','pair','side','expired','rewind','key','callback_failure'])
async def test_receipt_denials_never_reach_reservation_or_retry(monkeypatch,change):
    h=Harness();s=h.adapter();await s.connect_and_verify()
    other=None;called=[]
    clock=[100.];monkeypatch.setattr(mod.time,'monotonic',lambda:clock[0])
    handle=await s._prepare_reservation_quote(symbol='frxEURUSD',direction='CALL')
    pair,side,key='frxEURUSD','CALL',b'x'*32
    if change=='stop':s.stop()
    elif change=='reconnect':await s.connect_and_verify()
    elif change=='other_session':
        other=h.adapter();await other.connect_and_verify();s,other=other,s
    elif change=='other_handle':handle=object()
    elif change=='pair':pair='frxGBPUSD'
    elif change=='side':side='PUT'
    elif change=='expired':clock[0]=130.001
    elif change=='rewind':clock[0]=99.
    elif change=='key':key=b'x'
    def reserve(pid,scopes):
        called.append(1)
        if change=='callback_failure':raise RuntimeError('local denial')
        return 'should not reach'
    try:
        with pytest.raises(Exception):s._consume_reservation_quote(handle,symbol=pair,direction=side,local_key=key,reserve=reserve)
        assert len(called)==(1 if change=='callback_failure' else 0)
        with pytest.raises(Exception):s._consume_reservation_quote(handle,symbol=pair,direction=side,local_key=b'x'*32,reserve=reserve)
        assert len(called)==(1 if change=='callback_failure' else 0)
    finally:
        await s.close()
        if other:await other.close()


@pytest.mark.asyncio
async def test_public_quote_invalidates_previous_receipt_without_exposing_id():
    h=Harness();s=h.adapter();await s.connect_and_verify()
    try:
        handle=await s._prepare_reservation_quote(symbol='frxEURUSD',direction='PUT')
        quote=await s.proposal(symbol='frxEURUSD',direction='PUT')
        assert 'private-proposal' not in str(quote)
        with pytest.raises(Exception):s._consume_reservation_quote(handle,symbol='frxEURUSD',direction='PUT',local_key=b'x'*32,reserve=lambda *a:pytest.fail('reservation'))
        assert quote['can_buy'] is False
    finally:await s.close()
