"""Guarda de ambiente: tentativa de operar em REAL é SEMPRE bloqueada.

Direção registrada FORA do repo (canal do usuário): o botão REAL
fica, mas tentar operar em real mostra que o software está em
beta/demo e a função está indisponível. Este módulo é a fronteira fail-closed,
sem UI e sem wiring: o motor/executor chamam estas funções antes de falar
com a Deriv.

Fail-closed em tudo: ambiente ausente, vazio, desconhecido ou "real" =
bloqueado. Loginid OBRIGATORIO e com forma de identificador de conta
(t1e, decisão registrada: a prova de conta VIRTUAL e a resposta autenticada,
is_virtual=1/conta demo + USD + id==pin; o prefixo nao e mais trava),
revalidado a CADA operação. Nenhum método do client embrulhado passa pelo
__getattr__ (sem passthrough); "authorize" é bloqueado em call() porque pode
reautenticar em REAL. A exceção NUNCA carrega token, loginid completo
ou payload — só o motivo fixo.
"""
from __future__ import annotations

import hashlib
import hmac
import re

REASON = "beta/demo indisponível"
ALLOWED_ENVIRONMENTS = frozenset({"demo", "paper", "backtest"})
DEMO_LOGINID_PREFIX = "VRTC"
MAX_LOGINID_CHARS = 32
_TRADE_KEYS = ("buy", "proposal", "sell", "portfolio")
# authorize troca de conta/token: pode reautenticar o client em REAL por baixo
# do guarda — bloqueado SEMPRE, em qualquer ambiente.
_BLOCKED_KEYS = ("authorize", "authorize_token", "new_token")
_SENSITIVE_ATTRS = frozenset({
    "buy", "sell", "proposal", "portfolio", "authorize", "send", "request",
    "raw_call", "call_raw", "ws", "socket", "connection",
})


class RealModeBlocked(RuntimeError):
    """Operação em REAL bloqueada. Mensagem é SEMPRE o motivo fixo."""

    def __init__(self) -> None:
        super().__init__(REASON)


def assert_demo_environment(environment) -> str:
    """Exige ambiente demo/paper/backtest. Devolve o ambiente validado."""
    if not isinstance(environment, str) or not environment:
        raise RealModeBlocked()
    env = environment.strip().lower()
    if env not in ALLOWED_ENVIRONMENTS:
        raise RealModeBlocked()
    return env


def assert_demo_loginid(loginid) -> str:
    """Forma do identificador da conta (qualquer prefixo).

    t1e (decisão registrada): a PROVA de DEMO e a resposta AUTENTICADA
    (is_virtual=1/conta demo + moeda USD + account_id==pin); o prefixo
    NAO e mais trava (contas novas de wallet demo podem vir VRW ou DOT,
    nao so VRTC) e fica apenas logado (nunca o id inteiro). Aqui so a
    FORMA e conferida: fail-closed para vazio/longo/caractere estranho.
    """
    if not isinstance(loginid, str) or not loginid:
        raise RealModeBlocked()
    lid = loginid.strip()
    if re.fullmatch(r'[A-Za-z0-9_-]{4,%d}' % MAX_LOGINID_CHARS, lid) is None:
        raise RealModeBlocked()
    return lid


def demo_account_ref(loginid, key: bytes) -> str:
    """Pseudonimo ESTAVEL da conta demo verificada: revalida a forma do id e
    devolve HMAC truncado com prefixo sob a chave LOCAL PRIVADA do motor
    (memory_local_keys, gerada no primeiro uso) — nunca constante pública
    enumerável nem token Deriv. Sem chave privada não há pseudônimo."""
    if not isinstance(key, bytes) or len(key) < 16:
        raise ValueError("local_private_key_required")
    lid = assert_demo_loginid(loginid)
    digest = hmac.new(key, f"acct:{lid}".encode(),
                      hashlib.sha256).hexdigest()
    return f"vrtc-{digest[:16]}"


def _prova_demo_sessao(prova, lid):
    """t1f (registro:15): prova AUTENTICADA de demo verificada na
    sessao. Exige authenticated True + is_virtual 1/True + loginid==pin.
    t1g (Driver 04:10, literal decisão registrada): currency OBRIGATORIA e
    precisa ser 'USD' - a trava e demo + USD + id==pin, sem excecao."""
    if type(prova) is not dict:
        return False
    if prova.get('authenticated') is not True:
        return False
    iv = prova.get('is_virtual')
    if type(iv) not in (int, bool) or iv not in (1, True):
        return False
    if prova.get('loginid') != lid:
        return False
    if prova.get('currency') != 'USD':
        return False
    return True


def guard_deriv_client(client, *, environment, loginid: str | None = None,
                       session_proof=None):
    """Envolve um client Deriv SÓ com conta virtual verificada: loginid é
    OBRIGATÓRIO (sem ele não há prova de conta demo) e revalidado a cada
    operação. Métodos sensíveis do client original ficam inacessíveis —
    a única porta é call(), que revalida ambiente+loginid sempre que a
    requisição carrega chave de operação. Não guarda nem loga segredo.
    t1f (registro:15): trade (buy/proposal/sell/portfolio) SO
    encaminha com prova autenticada de demo verificada na sessao
    (session_proof); ambiente='demo' + forma de id NAO provam conta."""
    env = assert_demo_environment(environment)
    lid = assert_demo_loginid(loginid)  # None também bloqueia: sem prova, sem trade
    prova_ok = _prova_demo_sessao(session_proof, lid)

    class _GuardedClient:
        # Proveniência VERIFICADA do adapter, emitida na fronteira: só sessão
        # que passou pelos asserts acima carrega esta marca. O Executor grava
        # source_adapter_origin no journal a partir DAQUI, nunca de parâmetro
        # injetável — fixture/paper não recebe esta marca.
        session_provenance = {"origin": "deriv_demo_broker",
                              "environment": env, "loginid": lid}

        async def call(self, request):
            if isinstance(request, dict):
                if any(k in request for k in _BLOCKED_KEYS):
                    raise RealModeBlocked()  # troca de conta/token nunca passa
                if any(k in request for k in _TRADE_KEYS):
                    assert_demo_environment(env)
                    assert_demo_loginid(lid)
                    if not prova_ok:
                        # sem prova autenticada de demo, sem trade
                        raise RealModeBlocked()
            return await client.call(request)

        async def subscribe_channel(self, request):
            # Acompanhamento de contrato próprio (proposal_open_contract):
            # revalida ambiente+loginid, bloqueia troca de conta/token e
            # delega ao canal dedicado do client (settlement não pode cair
            # no call() genérico nem sumir no guarda).
            assert_demo_environment(env)
            assert_demo_loginid(lid)
            if isinstance(request, dict) and any(k in request for k in _BLOCKED_KEYS):
                raise RealModeBlocked()
            return await client.subscribe_channel(request)

        def drop_channel(self, req_id):
            return client.drop_channel(req_id)

        async def forget_once(self, subscription_id):
            assert_demo_environment(env)
            assert_demo_loginid(lid)
            return await client.forget_once(subscription_id)

        def __getattr__(self, name):
            # Sem passthrough: o guarda só expõe call(). Qualquer outro
            # método do client (buy, send_json, ws...) fica inacessível —
            # denylist sempre deixaria um bypass novo passar.
            if name in _SENSITIVE_ATTRS:
                raise RealModeBlocked()
            raise AttributeError(
                "guarda demo não expõe atributos do client; use call()")

    return _GuardedClient()
