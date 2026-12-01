"""PROTOTIPO OFFLINE da BuyPort (delta 41). NAO esta ligada ao Executor, ao Orchestrator nem a nenhum client real.

O que e: a porta que POSSUI proposal E buy e que revalida DENTRO dela, depois de cada await, antes de qualquer envio.
O que NAO e: autenticacao. Tipo fechado Python e capacidade em memoria nao autenticam nada (codigo no mesmo processo
pode subclassear); a barreira real continua sendo o SessionOwner autenticado + ausencia de fabrica de producao.
Producao e INCAPAZ de construir porta habilitada: a unica fabrica (offline_port) exige OfflineTransport, e DerivClient
nao e OfflineTransport. Nao ha rede, nao ha segredo, nao ha buy fora desta classe de teste.

Invariantes:
- reserva (INSERT da intencao em order_intents, BEGIN IMMEDIATE curto) -> gate final -> envio; nenhuma transacao SQLite
  atravessa rede; "pending=0" vale ANTES da reserva (qualquer intencao ativa, de qualquer escopo, bloqueia);
- STOP, troca/invalidacao de sessao (geracao), expiracao da proposta, moeda e custo sao rechecados apos o await da
  proposta e de novo apos a reserva; falha => intencao vira resolved_no_buy e NENHUM buy sai;
- timeout/erro/cancelamento do buy: intencao fica 'unknown' (ativa, bloqueia), NUNCA ha retry de buy;
- morte apos aceitacao e antes do commit: intencao permanece ativa e bloqueia as proximas compras (recuperacao
  read-only por evidencia do operador, F16).

Timeouts: asyncio.wait_for so limita transporte COOPERATIVO; transporte que engole CancelledError pode prolongar a
espera. Nao e deadline duro. O incidente no journal e melhor esforco; o `_fail_closed` e bloqueio local volatil
(em memoria, NAO sobrevive a restart nem vale para segunda porta/processo); durabilidade so da intent quando preservada. O rearme e por RearmEvidence tipada (rearm_durable); a FONTE do ReadResult nao e autenticada aqui.
Cancelamento: so o cancelamento ja agendado ANTES do ponto de cessao explicito e garantidamente tratado antes do
transporte. Cancelamento que chega depois da entrada no transporte e ambiguo (intent 'unknown'). Em Python < 3.12
wait_for pode devolver o resultado de uma task ja concluida engolindo um cancelamento concorrente: nao ha alegacao de
invariancia entre versoes alem do que os testes provam em cada versao rodada.
"""
from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import math
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal

from engine.application.session_binding import validate_binding
from engine.execution import buy_latch
from engine.execution.executor import TERMINAL_STATES, _tx, open_intent_conn

_CAP = object()           # capacidade interna; nao exportada para producao


class PortBlocked(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class AmbiguousBuy(RuntimeError):
    """O buy pode ter sido aceito. Intencao mantida ativa. NUNCA reenviar."""

    def __init__(self, reason: str, contract_id=None):
        super().__init__(reason)
        self.reason, self.contract_id = reason, contract_id


class FenceViolation(RuntimeError):
    """O backend recusou escrever: o fence nao autoriza mais o envio."""


class Fence:
    """Autoridade de envio IMUTAVEL (inclui digest do envelope proposal_id+preco) emitida pelo SessionOwner (nunca pelo chamador): vincula owner (identidade do objeto de
    sessao), conta (hash), geracao, moeda, DB/corte e a intent. Uso unico. Tipo Python nao e autenticacao."""
    __slots__ = ("_owner", "account_hash", "generation", "currency", "db_identity", "cut_epoch", "schema_version",
                 "intent_hash", "envelope_hash", "_sealed")

    def __init__(self, cap, owner, snap, intent_key, envelope):
        if cap is not _CAP:
            raise FenceViolation("fence_forged")
        object.__setattr__(self, "_owner", owner)
        for k, v in (("account_hash", snap.account_hash), ("generation", snap.generation), ("currency", snap.currency),
                     ("db_identity", snap.db_identity), ("cut_epoch", snap.cut_epoch),
                     ("schema_version", snap.schema_version),
                     ("intent_hash", hashlib.sha256(intent_key.encode()).hexdigest()),
                     ("envelope_hash", hashlib.sha256(repr(envelope).encode()).hexdigest())):
            object.__setattr__(self, k, v)
        object.__setattr__(self, "_sealed", True)

    def __setattr__(self, k, v):
        raise FenceViolation("fence_immutable")

    def __repr__(self):
        return f"Fence(gen={self.generation})"


class Reservation:
    """Reserva (intent gravada) como CAPACIDADE interna: so a porta a cunha (apos o INSERT em BEGIN IMMEDIATE). Liga
    chave/escopo/proposta/preco/sessao (session_uid, geracao, DB). O owner so emite Fence a partir de uma Reservation da
    PROPRIA sessao e uma unica vez; o chamador nao escolhe chave, proposta nem preco. Tipo Python nao e autenticacao."""
    __slots__ = ("key", "scope", "proposal_id", "price", "session_uid", "generation", "db_identity", "nonce", "_sealed")

    def __init__(self, cap, snap, key, proposal_id, price):
        if cap is not _CAP:
            raise FenceViolation("reservation_forged")
        for k, v in (("key", key), ("scope", snap.scope), ("proposal_id", str(proposal_id)), ("price", float(price)),
                     ("session_uid", snap.session_uid), ("generation", snap.generation),
                     ("db_identity", snap.db_identity), ("nonce", uuid.uuid4().hex)):
            object.__setattr__(self, k, v)
        object.__setattr__(self, "_sealed", True)

    def __setattr__(self, k, v):
        raise FenceViolation("reservation_immutable")

    def __repr__(self):
        return f"Reservation(gen={self.generation})"


class OfflineTransport:
    """Base do transporte FAKE. DerivClient nao herda disto; so fakes de teste herdam. write_buy aqui NAO confere o
    fence (fake simples); so um backend que confere sob a exclusao do owner no ultimo ponto de escrita (ver testes
    FencedBackend) prova o contrato."""
    async def write_buy(self, fence, proposal_id, price) -> dict:
        return await self.buy(proposal_id, price)

    async def proposal(self, params: dict) -> dict:
        raise NotImplementedError

    async def buy(self, proposal_id, price) -> dict:
        raise NotImplementedError

    async def portfolio(self) -> dict:
        raise NotImplementedError


class FencedTransport(OfflineTransport):
    """Backend OBRIGATORIO do ultimo write (delta 54, OFFLINE, BUY desabilitado por padrao). A conferencia do fence
    (authorize_write sob a exclusao do owner) e o write SINCRONO ficam na classe base, sem await entre eles. Subclasse so
    implementa `_raw_write(pid, price)` (SINCRONO) e, opcionalmente, `async _before_write()` (fila/reconnect, ANTES da
    exclusao). Sobrescrever write_buy ou declarar _raw_write async e recusado na definicao da classe. Nao e autenticacao:
    codigo no mesmo processo pode subclassear de outro jeito ou chamar _raw_write direto; o transporte real ainda nao existe.
    LIMITE DE GARANTIA: vale ate o ponto em que `_raw_write` DESPACHA a escrita de forma irrevogavel na conexao ja
    verificada. `_raw_write` que apenas ENFILEIRA para outra task/loop conferir depois NAO e write: a garantia nao cobre o
    que acontece apos o enqueue (invalidacao posterior nao cancela o envio). Se a biblioteca real so expoe send async, esse
    limite precisa de desenho proprio (despacho irrevogavel sem bloquear o loop); o fake aqui prova so ordem local, nao
    viabilidade de socket. STOP entre threads segue exigindo a mesma exclusao/invalidacao."""
    enforces_fence = True

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        if "write_buy" in cls.__dict__:
            raise TypeError("FencedTransport: write_buy nao pode ser sobrescrito")
        import inspect
        if "_raw_write" in cls.__dict__ and (inspect.iscoroutinefunction(cls._raw_write)
                                             or inspect.isasyncgenfunction(cls._raw_write)):
            raise TypeError("FencedTransport: _raw_write deve ser sincrono")

    _owner = None
    _stop = None

    def bind(self, owner, stop) -> None:
        if self._owner is not None and (self._owner is not owner or self._stop is not stop):
            raise FenceViolation("transport_already_bound")     # nem outro owner NEM outro stop (nada de trocar o guarda)
        self._owner, self._stop = owner, stop

    async def _before_write(self) -> None:
        return None

    def _raw_write(self, proposal_id, price) -> dict:
        raise FenceViolation("raw_write_disabled")           # BUY desabilitado ate haver backend real aprovado

    async def write_buy(self, fence, proposal_id, price) -> dict:
        await self._before_write()                           # fila/reconnect: ANTES da conferencia
        owner = self._owner
        if owner is None:
            raise FenceViolation("transport_not_bound")
        with owner.exclusion():
            owner.authorize_write(fence, self._stop, proposal_id, price)    # ultimo ponto: sem await ate o write
            return self._raw_write(proposal_id, price)


@dataclass(frozen=True)
class _Snap:
    generation: int
    scope: str
    currency: str
    account_hash: str       # hash do local_account_key (nao cru)
    db_identity: str
    cut_epoch: int
    schema_version: str
    session_uid: str        # identidade unica desta abertura de sessao (a geracao pode repetir em owner novo)
    link_epoch: int = 0     # so em sessao aberta a partir de um client: epoch/gen do client na abertura (0 = legado)
    link_gen: int = 0


_DIAG_ALLOW = frozenset({"GuardRefused", "RuntimeError", "OSError", "OperationalError", "DatabaseError", "ValueError"})


class Attempt:
    """Tentativa de abertura async: valor OPACO devolvido por begin_open_attempt. O owner NAO confia nos campos dele:
    compara a identidade de `_tok` com o registro privado da tentativa pendente. `job` e o DTO minimo para o worker
    (sem client, STOP nem loop). Token = protecao contra erro cooperativo, nao contra codigo hostil."""
    __slots__ = ("_tok", "job")

    def __init__(self, cap, tok, job):
        if cap is not _CAP:
            raise PortBlocked("attempt_forged")
        object.__setattr__(self, "_tok", tok)
        object.__setattr__(self, "job", job)

    def __setattr__(self, k, v):
        raise AttributeError("imutavel")

    def __repr__(self):
        return "<Attempt>"


class _Pending:
    __slots__ = ("tok", "ticket", "nonce", "loop", "stop", "client", "binding", "currency", "link", "origin_id",
                 "origin_key")

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


class SessionOwner:
    """Dono da sessao (prototipo): verifica o authorize (is_virtual == 1 exato, loginid, moeda), valida o binding,
    gera a geracao INTERNAMENTE e a invalida em reconnect/troca de conta. Nao guarda token."""

    def __init__(self):
        self._gen = 0
        self._snap: _Snap | None = None
        self._token = None                       # identidade da sessao atual (objeto novo a cada open)
        self._used: set = set()                  # intents que ja consumiram autoridade de envio
        self._issued: set = set()                # reservas que ja geraram Fence nesta sessao
        self._lock = threading.RLock()           # exclusao entre escrita ao socket e troca/invalidacao
        self._client = None                      # PRIVADO: client da sessao aberta por open_from_client (fora do _Snap)
        self._stop = None                        # STOP lido (nunca escrito) pelo owner na sessao ligada a client
        self._loop = None                        # loop proprietario da sessao ligada a client (definido em open_from_client)
        self._pending = None                     # PRIVADO: tentativa de abertura async pendente (fases begin/prepare/publish)
        self._seq = 0                            # nonce monotonico por owner (dois owners podem ter o mesmo nonce)

    def exclusion(self):
        """Contexto de exclusao: o backend o segura entre a conferencia do fence e o write. open/invalidate usam o mesmo."""
        return self._lock

    def issue_fence(self, reservation) -> Fence:
        """Emite Fence SO a partir de uma Reservation cunhada pela porta, da sessao ATUAL (session_uid/geracao/escopo/DB),
        nao emitida antes. Chave/proposta/preco vem da reserva. Nao consulta o ledger (a porta confirma a linha antes);
        `_issued` zera num open novo, mas a reserva e presa ao session_uid antigo e e recusada."""
        with self._lock:
            sn = self._live()
            if sn is None or self._token is None:
                raise FenceViolation("no_session")
            if type(reservation) is not Reservation:
                raise FenceViolation("reservation_required")
            if (reservation.session_uid, reservation.generation, reservation.scope, reservation.db_identity) != (
                    sn.session_uid, sn.generation, sn.scope, sn.db_identity):
                raise FenceViolation("reservation_not_current")
            if reservation.nonce in self._issued:
                raise FenceViolation("reservation_already_issued")
            self._issued.add(reservation.nonce)
            return Fence(_CAP, self._token, sn, reservation.key, (reservation.proposal_id, reservation.price))

    def authorize_write(self, fence, stop, proposal_id, price) -> None:
        """Chamar SOB `exclusion()`, imediatamente antes do write, com o MESMO proposal_id/preco que vai ao socket.
        Consome a autoridade (uso unico). Limites: issue_fence nao consulta o ledger e `_used` zera no open (nao prova que
        intent antiga nao seja reautorizavel); RLock so cobre trechos sincronos; STOP mutavel precisa da mesma disciplina
        de exclusao para garantia entre threads."""
        with self._lock:
            sn = self._live()
            if (type(fence) is not Fence or sn is None or fence._owner is not self._token
                    or (fence.account_hash, fence.generation, fence.currency, fence.db_identity, fence.cut_epoch,
                        fence.schema_version) != (sn.account_hash, sn.generation, sn.currency, sn.db_identity,
                                                  sn.cut_epoch, sn.schema_version)):
                raise FenceViolation("fence_not_current")
            if fence.envelope_hash != hashlib.sha256(repr((str(proposal_id), float(price))).encode()).hexdigest():
                raise FenceViolation("envelope_mismatch")      # outra proposta/preco com fence valido
            if getattr(stop, "stopped", True) is not False:
                raise FenceViolation("stopped")
            if fence.intent_hash in self._used:
                raise FenceViolation("fence_already_used")
            self._used.add(fence.intent_hash)

    def open(self, authorize, *, binding, expected_currency, db_manifest) -> int:
        with self._lock:
            self._pending = None                  # abertura LEGADA/sync invalida a tentativa async pendente
            return self._open(authorize, binding, expected_currency, db_manifest)

    def _open(self, authorize, binding, expected_currency, db_manifest) -> int:
        self._snap = None
        self._token = None
        try:
            a = authorize["authorize"]
            ok = (type(a.get("is_virtual")) is int and a["is_virtual"] == 1 and type(a.get("loginid")) is str
                  and a["loginid"] and a.get("currency") == expected_currency)
            ok = ok and isinstance(binding, dict) and binding.get("broker_account_id") == a["loginid"] \
                and binding.get("currency") == a["currency"]
            ok = ok and validate_binding(binding, expected_currency=expected_currency, db_manifest=db_manifest).consistent
            gen = self._gen + 1
            ok = ok and binding.get("broker_session_generation") == gen
        except Exception:
            ok = False
        if not ok:
            raise PortBlocked("session_not_verified")
        self._gen = gen
        self._token = object()                  # sessao nova: nunca reaproveita autoridade de intent antiga
        self._used = set()
        scope = "demo:" + hashlib.sha256(f"demo:{a['loginid']}".encode()).hexdigest()[:16]
        self._snap = _Snap(gen, scope, a["currency"],
                           hashlib.sha256(binding["local_account_key"].encode()).hexdigest()[:16],
                           binding["db_identity"], binding["cut_epoch"], binding["schema_version"],
                           uuid.uuid4().hex)
        return gen

    def invalidate(self) -> None:      # reconnect / troca de conta / STOP
        with self._lock:
            self._pending = None                  # invalidate tambem invalida a tentativa async pendente
            self._snap = None
            self._token = None
            self._gen += 1

    def snapshot(self):
        if self._client is None:
            return self._snap
        with self._lock:
            return self._live()

    # ---- sessao aberta a partir do MESMO client (PROPOSTA offline; so predicados locais, sem I/O e sem callbacks) ----
    def _client_view(self, client):
        """Leitura SINCRONA, sem I/O nem callbacks arbitrarios (chama os metodos da CLASSE DerivClient, nao overrides).
        Devolve (readiness, auth) coerentes ou levanta PortBlocked."""
        from engine.data.deriv_client import DerivClient
        if type(client) is not DerivClient:                    # subclasse recusada (nao blinda monkeypatch)
            raise PortBlocked("client_invalid")
        st = DerivClient.readiness_state(client)
        a = DerivClient.auth_state(client)
        if (type(st) is not dict or st.get("ready") is not True or type(a) is not dict
                or type(st.get("epoch")) is not int or type(st.get("gen")) is not int
                or (a.get("epoch"), a.get("gen")) != (st["epoch"], st["gen"])
                or type(a.get("is_virtual")) is not int or a["is_virtual"] != 1
                or type(a.get("loginid")) is not str or not a["loginid"] or type(a.get("currency")) is not str
                or not a["currency"]):
            raise PortBlocked("session_not_verified")
        return st, a

    @staticmethod
    def _running_loop():
        try:
            return asyncio.get_running_loop()
        except RuntimeError:
            return None

    def _live(self):
        """Snapshot ATUAL; na sessao ligada a client revalida por PUXADA a cada chamada e trava a invalidacao (one-way).
        Revoga o que for lido DEPOIS; nao revoga referencias ja entregues nem elimina a janela de efeito."""
        if self._client is None:
            return self._snap
        sn = self._snap
        if sn is None:
            return None
        try:
            if self._running_loop() is not self._loop:
                raise PortBlocked("wrong_loop")
            if getattr(self._stop, "stopped", True) is not False:
                raise PortBlocked("stopped")
            st, a = self._client_view(self._client)
            if ((st["epoch"], st["gen"]) != (sn.link_epoch, sn.link_gen)
                    or "demo:" + hashlib.sha256(f"demo:{a['loginid']}".encode()).hexdigest()[:16] != sn.scope
                    or a["currency"] != sn.currency):
                raise PortBlocked("link_changed")
        except BaseException as exc:                              # falha de leitura viva NUNCA mantem autoridade
            self._snap = None
            self._token = None
            self._client = None
            self._gen += 1
            if isinstance(exc, Exception):
                return None
            raise                                                  # CancelledError etc.: repropaga, ja revogada (one-way)
        return sn

    def open_from_client(self, client, *, binding, expected_currency, db_manifest, stop) -> int:
        """Abre a sessao a partir do authorize VIVO do client (evidencia is_virtual int 1 preservada no client).
        Excecao documentada a "toda falha invalida": recusar substituir sessao VIVA (session_active) preserva a anterior, apos
        revalidar o snapshot; falha DEPOIS de iniciada a abertura nova nao conserva estado anterior nem parcial.
        Sincrono (sem await), so DENTRO do loop em que o reader do client roda (loop proprietario; revalidado a cada leitura), recusa com STOP setado/ausente e recusa trocar sessao ATIVA
        (invalidate() explicito antes). Falha => nenhuma sessao publicada (a anterior ja estava revogada ou e recusada
        sem ser tocada). NAO cobre mudanca de DB/cut/schema (comparacao interna) nem autentica o broker."""
        with self._lock:
            self._pending = None                                 # abertura sync invalida a tentativa async pendente
            loop = self._running_loop()
            if loop is None:
                raise PortBlocked("no_running_loop")             # abertura bound exige estar DENTRO do loop do client
            if getattr(stop, "stopped", True) is not False:
                raise PortBlocked("stopped")
            if self._client is not None and self._live() is not None:
                raise PortBlocked("session_active")             # troca so apos invalidate() explicito
            if self._client is None and self._snap is not None:
                raise PortBlocked("session_active")             # sessao legada ativa: idem
            self._snap = None
            self._token = None
            self._client = None
            try:
                st, a = self._client_view(client)
                rd = client._reader
                if rd is None or rd.get_loop() is not loop:
                    raise PortBlocked("loop_alheio")             # reader do client pertence a OUTRO loop
                gen = self.open({"authorize": {"is_virtual": a["is_virtual"], "loginid": a["loginid"],
                                               "currency": a["currency"]}},
                                binding=binding, expected_currency=expected_currency, db_manifest=db_manifest)
                self._snap = dataclasses.replace(self._snap, link_epoch=st["epoch"], link_gen=st["gen"])
            except BaseException as exc:
                self._snap = None
                self._token = None
                self._client = None
                if isinstance(exc, PortBlocked):
                    raise
                if isinstance(exc, Exception):
                    raise PortBlocked("session_not_verified") from exc
                raise                                            # CancelledError etc.: repropaga sem sessao parcial
            self._client, self._stop, self._loop = client, stop, loop
            return gen

    # ---- abertura async em fases (PROPOSTA offline; NAO integrada; Modo A: so STOP OBSERVADO e detectado) ----
    def begin_open_attempt(self, client, *, binding, expected_currency, stop, origin) -> Attempt:
        """SYNC, dentro do loop do client. Recusas do open_from_client; NAO toca a sessao. Uma nova tentativa invalida a
        anterior. binding e copiado/congelado aqui."""
        from engine.execution.intent_guard import IntentDbGuard
        from engine.execution.open_prepare import Job
        with self._lock:
            loop = self._running_loop()
            if loop is None:
                raise PortBlocked("no_running_loop")
            if getattr(stop, "stopped", True) is not False:
                raise PortBlocked("stopped")
            if type(origin) is not IntentDbGuard or origin._closed:
                raise PortBlocked("origin_invalid")
            if (type(binding) is not dict or not all(type(k) is str for k in binding)
                    or type(binding.get("db_identity")) is not str or not binding["db_identity"]):
                raise PortBlocked("binding_invalid")
            if self._client is not None and self._live() is not None:
                raise PortBlocked("session_active")
            if self._client is None and self._snap is not None:
                raise PortBlocked("session_active")
            st, a = self._client_view(client)
            rd = client._reader
            if rd is None or rd.get_loop() is not loop:
                raise PortBlocked("loop_alheio")
            self._pending = None
            self._seq += 1
            ticket, tok = object(), object()
            key = origin.origin_key
            job = Job(ticket, self._seq, origin.origin_id, key[0], binding["db_identity"])
            self._pending = _Pending(tok=tok, ticket=ticket, nonce=self._seq, loop=loop, stop=stop, client=client,
                                     binding=tuple(sorted(binding.items())), currency=expected_currency,
                                     link=(st["epoch"], st["gen"], a["loginid"], a["currency"]),
                                     origin_id=origin.origin_id, origin_key=key)
            return Attempt(_CAP, tok, job)

    def cancel_attempt(self, att) -> bool:
        """Compare-and-clear: so cancela a tentativa ATUAL deste owner (identidade do token). Replay/outro owner = no-op."""
        with self._lock:
            if type(att) is Attempt and self._pending is not None and self._pending.tok is att._tok:
                self._pending = None
                return True
            return False

    def publish_open_attempt(self, att, prep) -> int:
        """SYNC, sob o lock. Tipo e pertencimento ANTES de qualquer acesso; consome a tentativa ANTES da validacao
        operacional (replay, publish 2x e falha de validacao nao reabrem). Tentativa velha nunca toca a sessao nova."""
        from engine.execution.open_prepare import Prepared
        with self._lock:
            if type(att) is not Attempt:
                raise PortBlocked("attempt_invalid")
            pend = self._pending
            if pend is None or pend.tok is not att._tok:
                raise PortBlocked("attempt_stale")
            self._pending = None
            bd = dict(pend.binding)
            if (type(prep) is not Prepared or prep.ticket is not pend.ticket or prep.nonce != pend.nonce
                    or prep.origin_id != pend.origin_id or (prep.path, prep.dev, prep.ino) != pend.origin_key
                    or prep.db_identity != bd.get("db_identity")):
                raise PortBlocked("prepared_invalid")
            if getattr(pend.stop, "stopped", True) is not False:
                raise PortBlocked("stopped")
            if self._running_loop() is not pend.loop:
                raise PortBlocked("wrong_loop")
            if (self._client is not None and self._live() is not None) or (self._client is None and self._snap is not None):
                raise PortBlocked("session_active")
            st, a = self._client_view(pend.client)
            if (st["epoch"], st["gen"], a["loginid"], a["currency"]) != pend.link:
                raise PortBlocked("link_changed")
            man = {"db_identity": prep.db_identity, "cut_epoch": prep.cut_epoch, "schema_version": prep.schema_version}
            return self.open_from_client(pend.client, binding=bd, expected_currency=pend.currency, db_manifest=man,
                                         stop=pend.stop)

    async def open_from_client_async(self, client, *, binding, expected_currency, stop, origin, _prepare=None):
        """Orquestracao UNICA: begin (sync) -> prepare em executor -> publish (sync). Qualquer BaseException cancela SO esta
        tentativa (compare-and-clear) e repropaga; falha do preparador vira PortBlocked sem sessao."""
        from engine.execution.open_prepare import read_manifest_ro
        att = self.begin_open_attempt(client, binding=binding, expected_currency=expected_currency, stop=stop,
                                      origin=origin)
        try:
            prep = await asyncio.get_running_loop().run_in_executor(None, _prepare or read_manifest_ro, att.job)
            return self.publish_open_attempt(att, prep)
        except BaseException as exc:
            self.cancel_attempt(att)
            if isinstance(exc, Exception) and not isinstance(exc, PortBlocked):
                err = PortBlocked("manifest_unreadable")
                err.diag = type(exc).__name__ if type(exc).__name__ in _DIAG_ALLOW else "other"   # so tipo allowlisted
                raise err from None                                # sem encadear a causa (mensagem pode ter payload)
            raise


def offline_port(*, session, transport, stop, intent_db_path, db_manifest_provider, max_age_s=5.0, clock=time.monotonic,
                 proposal_timeout_s=10.0, buy_timeout_s=15.0, require_fenced=True):
    if not isinstance(transport, OfflineTransport):
        raise TypeError("transporte nao e OfflineTransport: porta habilitada indisponivel fora de teste offline")
    if require_fenced and not isinstance(transport, FencedTransport):
        raise TypeError("transporte sem backend com fence obrigatorio (FencedTransport)")
    if isinstance(transport, FencedTransport):
        transport.bind(session, stop)
    return BuyPort(_cap=_CAP, session=session, transport=transport, stop=stop, intent_db_path=intent_db_path,
                   max_age_s=max_age_s, clock=clock, db_manifest_provider=db_manifest_provider,
                   proposal_timeout_s=proposal_timeout_s, buy_timeout_s=buy_timeout_s)


def _num(v):
    return (type(v) in (int, float, Decimal)) and not isinstance(v, bool) and math.isfinite(float(v))


class BuyPort:
    def __init__(self, *, _cap=None, session, transport, stop, intent_db_path, max_age_s, clock,
                 db_manifest_provider=None, proposal_timeout_s=10.0, buy_timeout_s=15.0):
        if _cap is not _CAP:
            raise PortBlocked("port_disabled")
        for v in (max_age_s, proposal_timeout_s, buy_timeout_s):          # TTL/timeouts: finitos, positivos, nao-bool
            if not _num(v) or float(v) <= 0:
                raise PortBlocked("config_invalid")
        if not callable(db_manifest_provider) or not callable(clock):
            raise PortBlocked("config_invalid")
        self._manifest, self._pt, self._bt = db_manifest_provider, float(proposal_timeout_s), float(buy_timeout_s)
        self._s, self._t, self._stop, self._clock, self._max_age = session, transport, stop, clock, float(max_age_s)
        self._ic = open_intent_conn(str(intent_db_path))
        self._iw = buy_latch.InflightWriter(self._ic)
        try:                                     # PARTIDA: latch duravel legivel e do DB certo, senao bloqueia (nunca cria limpo)
            buy_latch.read_latch(self._ic, self._manifest()["db_identity"])
            buy_latch.read_inflight(self._ic)
        except Exception as exc:
            self._ic.close()
            raise PortBlocked("latch_unreadable") from exc
        self._fail_closed = None                 # latch local volatil: intent nao gravada/removida apos possivel buy
        self._lock = asyncio.Lock()          # serializa reserve -> gate final -> envio (uma conta)

    def _gate(self, snap, t_recv=None, *, first=False):
        if getattr(self._stop, "stopped", True) is not False:
            raise PortBlocked("stopped")
        cur = self._s.snapshot()
        if cur is None or (snap is not None and cur != snap):
            raise PortBlocked("session_changed")
        if t_recv is not None:
            now = self._clock()
            if not _num(now) or not _num(t_recv) or not (0 <= float(now) - float(t_recv) <= self._max_age):
                raise PortBlocked("proposal_expired")      # TTL local (receipt-time), nao expiracao do broker
        return cur

    def _incident(self, kind, key) -> None:
        """Melhor esforco: registra incidente no journal. Nunca mascara a excecao original."""
        try:
            from engine.execution.executor import _journal
            with _tx(self._ic):
                _journal(self._ic, "buy_port_incident", {"kind": kind, "key_hash": hashlib.sha256(key.encode()).hexdigest()[:12]})
        except Exception:
            pass

    def _latch(self, reason, key) -> None:
        """Liga o latch local E tenta o duravel (melhor esforco; falha mantem o local ligado)."""
        self._fail_closed = reason
        try:
            with _tx(self._ic):
                buy_latch.set_latch(self._ic, reason, key)
        except Exception:
            pass

    def _mark(self, key, scope, expected, state, contract_id=None) -> bool:
        """True SO se exatamente 1 linha mudou, da chave+escopo esperados e no estado `expected`."""
        try:
            with _tx(self._ic):
                cur = self._ic.execute("UPDATE order_intents SET state=?, contract_id=COALESCE(?, contract_id)"
                                       " WHERE idempotency_key=? AND scope=? AND state=?",
                                       (state, contract_id, key, scope, expected))
                n = cur.rowcount
                if n == 1 and state == "resolved_no_buy":
                    self._iw.close_reserved(key)
            if n != 1:
                self._incident("intent_update_rowcount", key)
            return n == 1
        except Exception:
            self._incident("intent_update_error", key)
            return False

    def _begin_send(self, res) -> bool:
        """BEGIN IMMEDIATE curto (sem rede): confere intent (mesmo escopo/proposta/preco, state 'intent'), latch clear e
        faz reserved -> sending DURAVEL. Marca "envio em curso": rearm/recovery recusam intent com escritor possivelmente
        ativo. Nao prende transacao pela rede."""
        try:
            with _tx(self._ic):
                row = self._ic.execute("SELECT scope, proposal_id, ask_price, state FROM order_intents"
                                       " WHERE idempotency_key=?", (res.key,)).fetchone()
                if row != (res.scope, res.proposal_id, res.price, "intent"):
                    return False
                if buy_latch.read_latch(self._ic, res.db_identity) != "clear":
                    return False
                buy_latch.read_inflight(self._ic)
                return self._iw.begin(res.key, res.session_uid)
        except Exception:
            return False

    def _end_send(self, key) -> None:
        """Escritor desta porta terminou (retorno/erro). Falha => fica 'sending' (bloqueia rearm: fail-closed)."""
        ok = False
        try:
            with _tx(self._ic):
                ok = self._iw.end(key)                                  # exatamente 1 linha
            buy_latch.read_inflight(self._ic)                       # protocolo ainda integro apos o write
        except Exception:
            ok = False
        if not ok:
            self._incident("inflight_end_failed", key)
            self._latch("inflight_protocol_broken", key)           # fail-closed volatil + duravel quando possivel

    def _reserve(self, scope, decision_id, proposal_id, ask, db_identity, session_uid) -> str:
        key = f"{scope}:decision:{decision_id}"
        try:
            with _tx(self._ic):
                try:
                    if buy_latch.read_latch(self._ic, db_identity) != "clear":
                        raise PortBlocked("latched")             # estado duravel visto DENTRO do BEGIN IMMEDIATE
                except buy_latch.LatchUnreadable:
                    raise PortBlocked("latch_unreadable")
                try:
                    sending = buy_latch.read_inflight(self._ic)  # protocolo inteiro (DDL, triggers, referencia) + contagem
                except buy_latch.LatchUnreadable:
                    raise PortBlocked("latch_unreadable")
                if sending:
                    raise PortBlocked("send_in_progress")        # QUALQUER 'sending' (inclusive orfao/intent terminal)
                n = self._ic.execute("SELECT COUNT(*) FROM order_intents WHERE state NOT IN (?, ?)",
                                     TERMINAL_STATES).fetchone()[0]
                if n:
                    raise PortBlocked("pending_intents")       # so a PROPRIA intent (inexistente aqui) seria permitida
                self._ic.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id,"
                                 " ask_price, created_ms, state) VALUES (?,?,?,?,?,?, 'intent')",
                                 (key, scope, decision_id, str(proposal_id), float(ask), time.time_ns() // 1_000_000))
                self._iw.insert_reserved(key, session_uid)
        except PortBlocked:
            raise
        except sqlite3.Error:
            raise PortBlocked("intent_reserve_failed")          # nada de buy
        return key

    def rearm_durable(self, evidence) -> None:
        """Rearme SO por RearmEvidence tipada (ReadResult terminal do adapter RO vinculado a esta sessao/DB/corte, intent
        propria, sem outras pendencias). Nao ha rearme por string. Refusa => latch permanece."""
        buy_latch.rearm(self._ic, evidence, snap=self._s.snapshot())
        self._fail_closed = None

    async def read_portfolio(self):
        """Porta READ-ONLY de recuperacao: so com sessao valida; nunca compra."""
        snap = self._gate(None)
        try:
            res = await asyncio.wait_for(self._t.portfolio(), self._pt)
        except asyncio.TimeoutError:
            raise PortBlocked("portfolio_timeout")
        self._gate(snap)                                      # revalida DEPOIS do await
        return {"generation": snap.generation, "account_hash": snap.account_hash, "scope": snap.scope, "result": res}

    async def buy(self, req) -> dict:
        async with self._lock:
            try:
                did, stake, mx = req["decision_id"], req["stake"], req["max_cost"]
                ok = (type(did) is int and did > 0 and _num(stake) and float(stake) > 0 and _num(mx)
                      and float(mx) >= float(stake) and req["contract_type"] in ("CALL", "PUT")
                      and type(req["symbol"]) is str and req["symbol"] and type(req["duration_s"]) is int
                      and req["duration_s"] > 0 and req["duration_s"] % 60 == 0 and type(req["currency"]) is str)
            except Exception:
                ok = False
            if not ok:
                raise PortBlocked("request_invalid")
            if self._fail_closed is not None:
                raise PortBlocked("port_latched")
            snap = self._gate(None)
            if req["currency"] != snap.currency:
                raise PortBlocked("currency_mismatch")
            try:
                prop = await asyncio.wait_for(self._t.proposal({"proposal": 1, "amount": float(stake), "basis": "stake",
                                           "contract_type": req["contract_type"], "currency": snap.currency,
                                           "duration": req["duration_s"] // 60, "duration_unit": "m",
                                           "symbol": req["symbol"], "subscribe": 0}), self._pt)
            except asyncio.TimeoutError:
                raise PortBlocked("proposal_timeout")          # nada reservado, nada enviado
            t_recv = self._clock()
            self._gate(snap, t_recv)                              # pos-await
            try:
                p = prop["proposal"]
                pid, ask = p["id"], p["ask_price"]
                okp = type(pid) is str and pid and _num(ask) and 0 < float(ask) <= float(mx)
            except Exception:
                okp = False
            if not okp:
                raise PortBlocked("proposal_invalid_or_over_cost")
            try:                                                # manifesto do DB EXATO confrontado com o binding
                m = self._manifest()
                same = (isinstance(m, dict) and m.get("db_identity") == snap.db_identity
                        and m.get("cut_epoch") == snap.cut_epoch and m.get("schema_version") == snap.schema_version)
            except Exception:
                same = False
            if not same:
                raise PortBlocked("db_manifest_mismatch")
            key = self._reserve(snap.scope, did, pid, ask, snap.db_identity, snap.session_uid)
            res = Reservation(_CAP, snap, key, pid, float(ask))
            # Ponto de cessao EXPLICITO antes de criar a task de envio: pedidos de cancelamento ja agendados no
            # loop sao entregues aqui (em qualquer versao) e anulam a intent antes de qualquer entrada no transporte.
            try:
                await asyncio.sleep(0)
            except asyncio.CancelledError:
                self._mark(key, snap.scope, "intent", "resolved_no_buy")
                raise
            sent = [False]

            async def _send():
                # Corre DENTRO da task do wait_for: o gate final e a entrada no transporte ficam no MESMO passo
                # do event loop (sem await entre eles). Callbacks de STOP/invalidacao agendados no loop nao
                # passam entre o gate e o envio. O transporte real ainda precisa conferir geracao/stop no
                # ponto em que escreve ao socket (autoreconnect/await interno reabririam a janela).
                self._gate(snap, t_recv)
                if not self._begin_send(res):
                    raise PortBlocked("reservation_not_live")
                fence = self._s.issue_fence(res)
                sent[0] = True
                try:
                    return await self._t.write_buy(fence, pid, float(ask))
                finally:
                    self._end_send(key)

            try:
                # task explicita: o ponto de cessao ao loop e o mesmo em qualquer versao do Python (em 3.12 wait_for
                # de corrotina roda inline); o gate dentro de _send fecha a janela em ambos os casos.
                resp = await asyncio.wait_for(asyncio.ensure_future(_send()), self._bt)
            except BaseException as exc:
                if not sent[0]:                                   # falhou/cancelou ANTES de entrar no transporte
                    self._mark(key, snap.scope, "intent", "resolved_no_buy")
                    if isinstance(exc, PortBlocked):
                        raise
                    raise PortBlocked("cancelled_before_send") from exc
                ok = self._mark(key, snap.scope, "intent", "unknown")   # timeout/cancelamento/erro: ambiguo
                if not ok:
                    self._latch("intent_not_recorded", key)
                raise AmbiguousBuy("buy_outcome_unknown") from exc
            try:
                cid = resp["buy"]["contract_id"]
                good = type(cid) is int and cid > 0
            except Exception:
                good, cid = False, None
            if not good:
                if not self._mark(key, snap.scope, "intent", "unknown"):
                    self._latch("intent_not_recorded", key)
                raise AmbiguousBuy("buy_response_invalid")
            if not self._mark(key, snap.scope, "intent", "bought", cid):
                self._latch("intent_not_recorded", key)             # latch: nao depende do journal nem da intent
                raise AmbiguousBuy("commit_after_accept_failed", contract_id=cid)   # intent segue ativa
            return {"contract_id": cid, "ask_price": float(ask), "intent_key_hash": hashlib.sha256(key.encode()).hexdigest()[:12]}

    def close(self):
        self._ic.close()
