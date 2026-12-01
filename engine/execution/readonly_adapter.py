"""Adapter READ-ONLY de recuperacao (delta 45 B). OFFLINE, nao ligado a nada.

So le: portfolio e proposal_open_contract de UM contract_id. O tipo NAO tem buy/proposal/sell/authorize e monta apenas
requests da whitelist. Revalida a sessao DEPOIS do await, valida a estrutura e devolve um ReadResult vinculado a
conta/geracao/moeda. Um tipo sem buy ajuda mas NAO autentica a fonte: o transporte injetado e fake aqui, e o
resultado tem authority="none" (evidencia para o operador, nunca permissao). Ausencia no portfolio NAO prova ausencia
de compra (contrato expirado/vendido some): absence_is_proof=False sempre."""
from __future__ import annotations

import asyncio
import hashlib
import math
import time
from dataclasses import dataclass

from engine.data.deriv_client import DerivClient

_ALLOWED_OPS = ("portfolio", "proposal_open_contract")
_STATUS = ("open", "won", "lost", "sold")


class ReadRejected(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ReadResult:
    op: str
    generation: int
    account_hash: str
    scope: str
    currency: str
    payload: tuple            # contratos/estado ja validados (imutavel)
    found: bool | None        # proposal_open_contract: sempre True quando ha resultado (ausencia/forma desconhecida => rejeitado)
    db_identity: str = ""
    cut_epoch: int = 0
    schema_version: str = ""
    session_uid: str = ""     # identidade unica da sessao (a geracao pode repetir em owner novo)
    read_at_ms: int = 0       # instante da coleta/reconciliacao (relogio local)
    absence_is_proof: bool = False
    authority: str = "none"


class ClientReadTransport:
    """Transporte de leitura vinculado a UM DerivClient (o mesmo objeto do enlace de prontidao). So repassa requests da
    whitelist de leitura; erro de transporte vira ReadRejected (CancelledError passa). Nao autentica a fonte."""
    __slots__ = ("_c",)

    def __init__(self, client):
        if not isinstance(client, DerivClient):
            raise ReadRejected("client_invalid")
        self._c = client

    async def read(self, request):
        ops = [k for k in request if k in _ALLOWED_OPS]
        if len(ops) != 1 or set(request) - {"portfolio", "proposal_open_contract", "contract_id"}:
            raise ReadRejected("request_not_whitelisted")
        try:
            return await self._c.call(dict(request))
        except asyncio.CancelledError:
            raise
        except Exception:
            raise ReadRejected("transport_error")


def _num(v):
    return type(v) in (int, float) and not isinstance(v, bool) and math.isfinite(v)


class ReadOnlyAdapter:
    def __init__(self, *, session, transport, timeout_s=10.0, clock_ms=lambda: time.time_ns() // 1_000_000,
                 link_state=None, _client=None):
        if not _num(timeout_s) or timeout_s <= 0:
            raise ReadRejected("config_invalid")
        if link_state is not None and not callable(link_state):
            raise ReadRejected("config_invalid")
        if _client is not None and (not isinstance(_client, DerivClient) or type(transport) is not ClientReadTransport
                                    or transport._c is not _client):
            raise ReadRejected("config_invalid")      # vinculo validado no construtor: enlace A + transporte B => recusado
        self._client = _client        # so via bound_to_client: enlace = readiness_state() do MESMO client do transporte
        self._link = link_state      # OPCIONAL (callable -> dict tipo DerivClient.lifecycle_clean_state); None = sem esta checagem
        self._s, self._t, self._timeout = session, transport, float(timeout_s)
        self._clock_ms = clock_ms

    @classmethod
    def bound_to_client(cls, *, session, client, timeout_s=10.0, clock_ms=lambda: time.time_ns() // 1_000_000):
        """Vinculo EXPLICITO: transporte e enlace (epoch/gen/ready) saem do MESMO DerivClient; sem callback alheio.
        Prontidao LOCAL obrigatoria (ready True) antes e depois do await, com epoch+gen iguais. Nao liga sessao<->client
        (conta/moeda/corte) nem autentica a fonte; offline."""
        return cls(session=session, transport=ClientReadTransport(client), timeout_s=timeout_s, clock_ms=clock_ms,
                   _client=client)

    def _check_account(self, snap):
        """So no caminho bound: o authorize VIVO do client (loginid/currency, gen+epoch atuais) tem de bater com o
        snapshot da sessao (scope derivado do loginid e moeda). Fail-closed. Nao autentica o broker nem o servidor."""
        if self._client is None:
            return
        try:
            a = self._client.auth_state()
        except Exception:
            raise ReadRejected("link_state_error")
        if type(a) is not dict or type(a.get("loginid")) is not str or not a["loginid"] or type(a.get("currency")) is not str:
            raise ReadRejected("session_client_mismatch")
        scope = "demo:" + hashlib.sha256(f"demo:{a['loginid']}".encode()).hexdigest()[:16]
        if scope != snap.scope or a["currency"] != snap.currency:
            raise ReadRejected("session_client_mismatch")

    def _link_key(self):
        """Captura (epoch, gen) do enlace se configurado. FAIL-CLOSED: erro, forma inesperada, tipos nao-int ou clean
        diferente de True => rejeita. clean=True NAO prova conectado/autorizado (so ausencia de dirty/closing/cleanup)."""
        if self._client is not None:
            try:
                st = self._client.readiness_state()
            except Exception:
                raise ReadRejected("link_state_error")
            if (type(st) is not dict or st.get("ready") is not True or type(st.get("epoch")) is not int
                    or type(st.get("gen")) is not int):
                raise ReadRejected("link_not_ready")
            return (st["epoch"], st["gen"])
        if self._link is None:
            return None
        try:
            st = self._link()
        except Exception:
            raise ReadRejected("link_state_error")
        if (type(st) is not dict or st.get("clean") is not True or type(st.get("epoch")) is not int
                or type(st.get("gen")) is not int):
            raise ReadRejected("link_not_clean")
        return (st["epoch"], st["gen"])

    async def _read(self, request):
        ops = [k for k in request if k in _ALLOWED_OPS]
        extra = set(request) - {"portfolio", "proposal_open_contract", "contract_id"}
        if len(ops) != 1 or extra:
            raise ReadRejected("request_not_whitelisted")
        snap = self._s.snapshot()
        if snap is None:
            raise ReadRejected("no_session")
        key = self._link_key()
        self._check_account(snap)
        try:
            resp = await asyncio.wait_for(self._t.read(dict(request)), self._timeout)
        except asyncio.TimeoutError:
            raise ReadRejected("read_timeout")
        if self._s.snapshot() != snap:                  # revalida DEPOIS do await
            raise ReadRejected("session_changed")
        if self._link_key() != key:                     # enlace (epoch+gen) revalidado DEPOIS do await; tambem recusa nao-clean
            raise ReadRejected("link_changed")
        self._check_account(snap)                       # conta/moeda do client vivo ainda iguais a da sessao
        op = next(k for k in request if k in _ALLOWED_OPS)
        if type(resp) is not dict or "error" in resp:   # erro do envelope ANTES de interpretar o payload
            raise ReadRejected("envelope_error_or_not_dict")
        mt = resp.get("msg_type")
        if mt is not None and mt != op:
            raise ReadRejected("msg_type_mismatch")
        echo = resp.get("echo_req")
        if echo is not None:
            if type(echo) is not dict or op not in echo or echo.get("contract_id") != request.get("contract_id"):
                raise ReadRejected("echo_req_mismatch")
        return snap, resp

    def _result(self, op, snap, payload, found):
        now = self._clock_ms()
        if type(now) is not int or now <= 0:
            raise ReadRejected("clock_invalid")
        return ReadResult(op, snap.generation, snap.account_hash, snap.scope, snap.currency, payload, found,
                          snap.db_identity, snap.cut_epoch, snap.schema_version, snap.session_uid, now)

    async def read_portfolio(self) -> ReadResult:
        snap, resp = await self._read({"portfolio": 1})
        try:
            contracts = resp["portfolio"]["contracts"]
            ids = tuple(c["contract_id"] for c in contracts)
            ok = isinstance(contracts, list) and all(type(i) is int and i > 0 for i in ids) and len(set(ids)) == len(ids)
        except Exception:
            ok = False
        if not ok:
            raise ReadRejected("portfolio_structure_invalid")
        return self._result("portfolio", snap, ids, None)

    async def read_contract(self, contract_id) -> ReadResult:
        if type(contract_id) is not int or contract_id <= 0:
            raise ReadRejected("contract_id_invalid")
        snap, resp = await self._read({"proposal_open_contract": 1, "contract_id": contract_id})
        try:
            p = resp["proposal_open_contract"]
            # forma suportada: dict nao vazio. None/False/0/[]/''/{} = erro de protocolo (nao e "ausencia").
            sold = p["is_sold"]
            sold_ok = type(sold) is bool or (type(sold) is int and sold in (0, 1))
            ok = (type(p) is dict and p["contract_id"] == contract_id and type(p["contract_id"]) is int
                  and p["status"] in _STATUS and _num(p["profit"]) and sold_ok
                  and not (p["status"] == "open" and bool(sold)))      # unica incoerencia que rejeito: aberto E vendido
        except Exception:
            ok = False
        if not ok:
            raise ReadRejected("contract_structure_invalid_or_mismatch")
        return self._result("contract", snap, ((contract_id, p["status"], float(p["profit"]), bool(p["is_sold"])),), True)
