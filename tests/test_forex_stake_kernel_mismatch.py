import socket as std_socket
from decimal import Decimal

import pytest

import test_driver_v22d_acceptance as acc


@pytest.fixture(autouse=True)
def offline_only(monkeypatch):
    def deny_network(*args, **kwargs):
        raise AssertionError('offline tests must never connect to a network')

    monkeypatch.setattr(std_socket.socket, 'connect', deny_network)
    monkeypatch.setattr(std_socket.socket, 'connect_ex', deny_network)
    monkeypatch.setattr(std_socket, 'create_connection', deny_network)


def _clock():
    return {'ms': acc.E + 200, 'mono': 164.2}


@pytest.mark.asyncio
async def test_kernel_recusa_stake_do_args_diferente_do_binding(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_with_wrong_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result['stake_usd'] = Decimal('2')
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_with_wrong_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        with pytest.raises(ValueError, match='stake_mismatch_binding'):
            await kernel.dispatch_once()
        assert ws.transport.sent == []
    finally:
        con.close()


@pytest.mark.asyncio
async def test_kernel_aceita_stake_do_args_igual_ao_binding(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_with_binding_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result['stake_usd'] = Decimal('1')
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_with_binding_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        result = await kernel.dispatch_once()
        assert result['status'] == 'written_unknown_awaiting_receipt'
        assert len(acc.frames(ws)) == 1
    finally:
        con.close()


@pytest.mark.asyncio
async def test_kernel_normaliza_stake_do_args_antes_de_comparar(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_with_string_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result['stake_usd'] = '1.00'
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_with_string_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        result = await kernel.dispatch_once()
        assert result['status'] == 'written_unknown_awaiting_receipt'
        assert len(acc.frames(ws)) == 1
    finally:
        con.close()


@pytest.mark.asyncio
async def test_kernel_recusa_stake_invalido_do_args(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_with_invalid_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result['stake_usd'] = 'abc'
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_with_invalid_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        with pytest.raises(ValueError, match='invalid_stake'):
            await kernel.dispatch_once()
        assert ws.transport.sent == []
    finally:
        con.close()


@pytest.mark.asyncio
async def test_kernel_sem_stake_no_args_usa_o_do_binding(tmp_path, monkeypatch):
    clock = _clock()
    original = acc.evidence

    def evidence_without_stake(*args, **kwargs):
        result = original(*args, **kwargs)
        result.pop('stake_usd')
        return result

    monkeypatch.setattr(acc, 'evidence', evidence_without_stake)
    con, ws, _calls, kernel = await acc.kernel_case(tmp_path, clock)
    try:
        result = await kernel.dispatch_once()
        assert result['status'] == 'written_unknown_awaiting_receipt'
        assert len(acc.frames(ws)) == 1
    finally:
        con.close()
