"""Guarda de ambiente: REAL sempre bloqueado com o motivo fixo."""
import asyncio

import pytest

from engine.ops.demo_guard import (
    REASON, RealModeBlocked, assert_demo_environment, assert_demo_loginid,
    guard_deriv_client)


def test_motivo_exato():
    assert REASON == "beta/demo indisponível"
    with pytest.raises(RealModeBlocked, match="beta/demo indisponível"):
        assert_demo_environment("real")


def test_ambiente_fail_closed():
    for ruim in ("real", "REAL", "Real", "", None, 123, "live", "production"):
        with pytest.raises(RealModeBlocked):
            assert_demo_environment(ruim)
    for bom in ("demo", "paper", "backtest", " DEMO "):
        assert_demo_environment(bom) in ("demo", "paper", "backtest")


def test_loginid_so_virtual():
    # t1e (decisão registrada): a PROVA de demo e a resposta autenticada
    # (is_virtual=1/conta demo + USD + id==pin); aqui so a FORMA do id e
    # conferida, sem trava de prefixo (VRTC/VRW/DOT e ate CR passam na
    # forma: um CR real segue BLOQUEADO na validacao da sessao, onde a
    # resposta autenticada prova is_virtual=1).
    for bom in ("VRTC1234567", "VRW987654", "DOT-ab_12", "CR1234567"):
        assert_demo_loginid(bom)
    for ruim in ("", None, "VR", "V1", "VRTC 123", "abc$def",
                 "VRTC" + "1" * 40):
        with pytest.raises(RealModeBlocked):
            assert_demo_loginid(ruim)


def test_wrapper_revalida_em_cada_operacao():
    chamadas = []

    class FakeClient:
        async def call(self, request):
            chamadas.append(request)
            return {"ok": True}

    # EMENDA t1f (registro:15): trade SO encaminha com prova
    # autenticada de demo verificada na sessao; ping segue livre.
    prova = dict(authenticated=True, is_virtual=1, loginid="VRTC1234567",
                 currency="USD")
    g = guard_deriv_client(FakeClient(), environment="demo",
                           loginid="VRTC1234567", session_proof=prova)
    asyncio.run(g.call({"ping": 1}))
    asyncio.run(g.call({"buy": "x", "price": 1.0}))
    assert len(chamadas) == 2
    with pytest.raises(RealModeBlocked):
        guard_deriv_client(FakeClient(), environment="real",
                           loginid="VRTC1234567")
    with pytest.raises(RealModeBlocked):
        guard_deriv_client(FakeClient(), environment="demo",
                           loginid="CR 123")


def test_guard_trade_sem_prova_autenticada_recusa():
    # t1f (registro:15, regressao reproduzida por ele): id CR +
    # environment='demo' SEM prova autenticada NAO encaminha BUY.
    chamadas = []

    class FakeClient:
        async def call(self, request):
            chamadas.append(request)
            return {"ok": True}

    g = guard_deriv_client(FakeClient(), environment="demo",
                           loginid="CR123456")
    asyncio.run(g.call({"ping": 1}))
    assert len(chamadas) == 1
    with pytest.raises(RealModeBlocked):
        asyncio.run(g.call({"buy": "x", "price": 1.0}))
    with pytest.raises(RealModeBlocked):
        asyncio.run(g.call({"proposal": "x", "amount": 1.0}))
    assert len(chamadas) == 1


def test_guard_trade_prova_real_recusa():
    # t1f (registro:15): resposta com is_virtual=0 (conta REAL)
    # recusa trade mesmo com id na forma e ambiente demo declarado.
    class FakeClient:
        async def call(self, request):
            return {"ok": True}

    g = guard_deriv_client(FakeClient(), environment="demo",
                           loginid="CR123456",
                           session_proof=dict(authenticated=True,
                                              is_virtual=0,
                                              loginid="CR123456",
                                              currency="USD"))
    with pytest.raises(RealModeBlocked):
        asyncio.run(g.call({"buy": "x", "price": 1.0}))


def test_guard_trade_prova_sem_moeda_ou_nao_usd_recusa():
    # t1g (Driver 04:10): currency OBRIGATORIA - sem a chave ou com
    # moeda != USD, trade recusa mesmo com is_virtual=1 e id==pin.
    class FakeClient:
        async def call(self, request):
            return {"ok": True}

    base = dict(authenticated=True, is_virtual=1, loginid="CR123456")
    for prova in (dict(base),
                  dict(base, currency="EUR"),
                  dict(base, currency=None)):
        g = guard_deriv_client(FakeClient(), environment="demo",
                               loginid="CR123456", session_proof=prova)
        with pytest.raises(RealModeBlocked):
            asyncio.run(g.call({"buy": "x", "price": 1.0}))


def test_guard_trade_prova_com_prefixo_novo_encaminha():
    # t1f (decisão registrada): prefixo NAO e trava - CR/DOT/VRW com prova
    # demo autenticada encaminha trade.
    chamadas = []

    class FakeClient:
        async def call(self, request):
            chamadas.append(request)
            return {"ok": True}

    g = guard_deriv_client(FakeClient(), environment="demo",
                           loginid="DOT95078081",
                           session_proof=dict(authenticated=True,
                                              is_virtual=1,
                                              loginid="DOT95078081",
                                              currency="USD"))
    asyncio.run(g.call({"buy": "x", "price": 1.0}))
    assert len(chamadas) == 1


def test_excecao_nao_vaza_dados():
    try:
        assert_demo_loginid("CR 987654321")
    except RealModeBlocked as exc:
        assert str(exc) == "beta/demo indisponível"
        assert "CR 987654321" not in str(exc)
