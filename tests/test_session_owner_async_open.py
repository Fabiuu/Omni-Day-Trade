"""PROPOSTA offline (lote 2, fases async de abertura). Servidor FAKE em 127.0.0.1, DB temporario, sem broker/rede real.
Prova predicados locais cooperativos: nonce/token por owner, consumo unico, compare-and-clear, Prepared ligado a origem,
STOP OBSERVADO (Modo A: pulso set/clear NAO e detectado). NAO autentica, NAO integra reserva/rearm, NAO revoga referencias
entregues, nao prova responsividade do loop."""
import asyncio
import contextlib
import tempfile
import threading
from pathlib import Path

import pytest

from engine.execution.buy_port import Attempt, PortBlocked, SessionOwner
from engine.execution.intent_guard import IntentDbGuard
from engine.execution.open_prepare import Job, Prepared, read_manifest_ro
from test_buy_port_offline import AUTH, binding
from test_intent_guard import mk
from test_session_owner_from_client import Stop, assert_no_session, with_client

CUT = "1762630759"


@contextlib.contextmanager
def dbs(n=1):
    with tempfile.TemporaryDirectory() as d:
        ps = [mk(Path(d), name=f"i{i}.db", cut=CUT) for i in range(n)]
        gs = [IntentDbGuard(p) for p in ps]
        try:
            yield ps, gs
        finally:
            for g in gs:
                g.close()


def bnd(s, **kw):
    return binding(s._gen + 1, schema_version="F16v5", **kw)


def begin(s, c, g, stop=None, **kw):
    return s.begin_open_attempt(c, binding=kw.pop("binding", bnd(s)), expected_currency="USD",
                                stop=stop if stop is not None else Stop(), origin=g)


@with_client
async def test_H1_feliz_manifesto_vem_do_db_e_sessao_publicada(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        gen = await s.open_from_client_async(c, binding=bnd(s), expected_currency="USD", stop=Stop(), origin=g)
        sn = s.snapshot()
        assert gen == 1 and sn is not None and (sn.db_identity, sn.cut_epoch, sn.schema_version) == ("db-abc", int(CUT), "F16v5")
        assert s._pending is None
        with pytest.raises(PortBlocked) as e:                       # sessao ativa: nova async recusa e nao toca a atual
            await s.open_from_client_async(c, binding=bnd(s), expected_currency="USD", stop=Stop(), origin=g)
        assert e.value.reason == "session_active" and s.snapshot() == sn


@with_client
async def test_H2_F1_aberturas_A_e_B_A_velha_recusa_B_publica(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        a, b = begin(s, c, g), begin(s, c, g)
        pa, pb = read_manifest_ro(a.job), read_manifest_ro(b.job)
        with pytest.raises(PortBlocked) as e:
            s.publish_open_attempt(a, pa)
        assert e.value.reason == "attempt_stale" and s.snapshot() is None and s._pending is not None   # B segue pendente
        assert s.publish_open_attempt(b, pb) == 1
        sn = s.snapshot()
        with pytest.raises(PortBlocked):
            s.publish_open_attempt(a, pa)                           # A de novo: continua recusada
        assert s.snapshot() == sn


@with_client
async def test_H3_F2_F6_cancelamento_de_A_so_cancela_A_e_conclusao_tardia_nao_toca_B(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        gate, started = threading.Event(), threading.Event()

        def slow(job):
            started.set()
            gate.wait(5)
            return read_manifest_ro(job)
        ta = asyncio.create_task(s.open_from_client_async(c, binding=bnd(s), expected_currency="USD", stop=Stop(),
                                                          origin=g, _prepare=slow))
        while not started.is_set():
            await asyncio.sleep(0.01)
        b = begin(s, c, g)                                          # B: invalida A
        assert s.publish_open_attempt(b, read_manifest_ro(b.job)) == 1
        sn = s.snapshot()
        ta.cancel()
        with pytest.raises(asyncio.CancelledError):                 # CancelledError repropaga
            await ta
        gate.set()                                                  # a thread de A conclui TARDE
        await asyncio.sleep(0.05)
        assert s.snapshot() == sn and s._pending is None            # B intacta; A nao publicou nem revogou


@with_client
async def test_H3b_cancel_de_A_nao_limpa_B_pendente(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        gate, started = threading.Event(), threading.Event()

        def slow(job):
            started.set()
            gate.wait(5)
            return read_manifest_ro(job)
        ta = asyncio.create_task(s.open_from_client_async(c, binding=bnd(s), expected_currency="USD", stop=Stop(),
                                                          origin=g, _prepare=slow))
        while not started.is_set():
            await asyncio.sleep(0.01)
        b = begin(s, c, g)                                          # B pendente (ainda nao publicada)
        ta.cancel()
        with pytest.raises(asyncio.CancelledError):
            await ta
        gate.set()
        assert s._pending is not None                               # o cancel de A (compare-and-clear) NAO limpou B
        assert s.publish_open_attempt(b, read_manifest_ro(b.job)) == 1


@with_client
async def test_H4_F3_replay_e_consumo_antes_da_validacao(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        a = begin(s, c, g)
        p = read_manifest_ro(a.job)
        bad = Prepared(object(), p.nonce, p.origin_id, p.path, p.dev, p.ino, p.db_identity, p.cut_epoch, p.schema_version, "clear")
        with pytest.raises(PortBlocked) as e:
            s.publish_open_attempt(a, bad)                          # falha de validacao CONSOME a tentativa
        assert e.value.reason == "prepared_invalid" and s._pending is None
        with pytest.raises(PortBlocked) as e:
            s.publish_open_attempt(a, p)                            # mesmo com o Prepared certo: nao reabre
        assert e.value.reason == "attempt_stale" and s.snapshot() is None
        a2 = begin(s, c, g)
        assert s.publish_open_attempt(a2, read_manifest_ro(a2.job)) == 1
        with pytest.raises(PortBlocked):
            s.publish_open_attempt(a2, read_manifest_ro(a2.job))   # publish 2x


@with_client
async def test_H5_F4_invalidate_e_aberturas_legadas_invalidam_a_tentativa(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        a = begin(s, c, g); pa = read_manifest_ro(a.job)
        s.invalidate()
        with pytest.raises(PortBlocked) as e:
            s.publish_open_attempt(a, pa)
        assert e.value.reason == "attempt_stale" and s.snapshot() is None
        a = begin(s, c, g); pa = read_manifest_ro(a.job)            # B sync open_from_client entre begin e publish
        gen = s.open_from_client(c, binding=bnd(s), expected_currency="USD",
                                 db_manifest={"db_identity": "db-abc", "cut_epoch": int(CUT), "schema_version": "F16v5"},
                                 stop=Stop())
        sn = s.snapshot()
        with pytest.raises(PortBlocked):
            s.publish_open_attempt(a, pa)
        assert s.snapshot() == sn and gen == sn.generation       # A recusa; B intacta
        s2, c2 = SessionOwner(), c
        a = begin(s2, c2, g); pa = read_manifest_ro(a.job)
        s2.open(AUTH, binding=binding(1), expected_currency="USD",
                db_manifest={"db_identity": "db-abc", "cut_epoch": 1762630759, "schema_version": "f16"})   # open LEGADO
        sn2 = s2.snapshot()
        with pytest.raises(PortBlocked):
            s2.publish_open_attempt(a, pa)
        assert s2.snapshot() == sn2 and sn2 is not None


@with_client
async def test_H6_F5_falha_de_A_depois_de_B_nao_altera_B(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        gate, started = threading.Event(), threading.Event()

        def falha(job):
            started.set()
            gate.wait(5)
            raise RuntimeError("segredo-nao-deve-vazar")
        ta = asyncio.create_task(s.open_from_client_async(c, binding=bnd(s), expected_currency="USD", stop=Stop(),
                                                          origin=g, _prepare=falha))
        while not started.is_set():
            await asyncio.sleep(0.01)
        b = begin(s, c, g)
        assert s.publish_open_attempt(b, read_manifest_ro(b.job)) == 1
        sn = s.snapshot()
        gate.set()
        with pytest.raises(PortBlocked) as e:
            await ta
        assert e.value.reason == "manifest_unreadable" and s.snapshot() == sn


@with_client
async def test_H7_F7_F15_prepared_de_outro_db_ou_origem_e_fabricado_recusam(mkc, st):
    with dbs(2) as (ps, (g, g2)):
        s, c = SessionOwner(), await mkc()
        a = begin(s, c, g)
        j = a.job
        outro_path = Job(j.ticket, j.nonce, j.origin_id, ps[1], j.db_identity)      # outro DB, MESMOS campos (latch/cut/schema)
        with pytest.raises(PortBlocked) as e:
            s.publish_open_attempt(a, read_manifest_ro(outro_path))
        assert e.value.reason == "prepared_invalid" and s.snapshot() is None
        a = begin(s, c, g)
        j = a.job
        outra_origem = Job(j.ticket, j.nonce, g2.origin_id, j.path, j.db_identity)
        with pytest.raises(PortBlocked):
            s.publish_open_attempt(a, read_manifest_ro(outra_origem))
        a = begin(s, c, g)
        p = read_manifest_ro(a.job)
        fab = Prepared(object(), p.nonce, p.origin_id, p.path, p.dev, p.ino, p.db_identity, p.cut_epoch, p.schema_version, "clear")
        with pytest.raises(PortBlocked):
            s.publish_open_attempt(a, fab)                          # fabricado sem o ticket do owner
        a = begin(s, c, g)
        with pytest.raises(PortBlocked):
            s.publish_open_attempt(a, "nao-e-prepared")
        assert s.snapshot() is None


@with_client
async def test_H8_F8_prepared_de_outra_tentativa_recusa(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        a1 = begin(s, c, g); p1 = read_manifest_ro(a1.job)
        a2 = begin(s, c, g)
        with pytest.raises(PortBlocked) as e:
            s.publish_open_attempt(a2, p1)                          # ticket/nonce da tentativa 1
        assert e.value.reason == "prepared_invalid" and s.snapshot() is None


@with_client
async def test_H9_F14_dois_owners_com_mesmo_nonce_nao_se_consomem_nem_se_cancelam(mkc, st):
    with dbs() as (ps, (g,)):
        o1, o2, c = SessionOwner(), SessionOwner(), await mkc()
        a1, a2 = begin(o1, c, g), begin(o2, c, g)
        assert a1.job.nonce == a2.job.nonce == 1
        with pytest.raises(PortBlocked) as e:
            o2.publish_open_attempt(a1, read_manifest_ro(a1.job))   # Attempt do owner 1 no owner 2
        assert e.value.reason == "attempt_stale" and o2._pending is not None      # NAO consumiu a de o2
        assert o2.cancel_attempt(a1) is False and o2._pending is not None
        assert o2.publish_open_attempt(a2, read_manifest_ro(a2.job)) == 1
        assert o1._pending is not None and o1.snapshot() is None


@with_client
async def test_H10_F16_replay_de_cancel_antigo_nao_toca_tentativa_nova(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        a = begin(s, c, g)
        assert s.cancel_attempt(a) is True and s._pending is None
        b = begin(s, c, g)
        assert s.cancel_attempt(a) is False and s._pending is not None
        assert s.publish_open_attempt(b, read_manifest_ro(b.job)) == 1


@with_client
async def test_H11_F9_attempt_imutavel_e_binding_copiado(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        bd = bnd(s)
        a = begin(s, c, g, binding=bd)
        bd["currency"] = "EUR"; bd["broker_account_id"] = "OUTRA"; bd["db_identity"] = "db-x"      # mutacao DEPOIS do begin
        with pytest.raises(AttributeError):
            a.job = None
        with pytest.raises(PortBlocked):
            Attempt(object(), object(), a.job)                       # nao se fabrica Attempt
        with pytest.raises(PortBlocked):
            s.publish_open_attempt(object(), read_manifest_ro(a.job))   # tipo ANTES de qualquer acesso
        assert s._pending is not None                                # tipo errado NAO consome
        assert s.publish_open_attempt(a, read_manifest_ro(a.job)) == 1
        assert s.snapshot().currency == "USD" and s.snapshot().db_identity == "db-abc"


@with_client
async def test_H12_F10_STOP_observado_recusa_e_pulso_NAO_e_detectado(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        stp = Stop()
        a = begin(s, c, g, stop=stp); pa = read_manifest_ro(a.job)
        stp.stopped = True                                           # observado no publish
        with pytest.raises(PortBlocked) as e:
            s.publish_open_attempt(a, pa)
        assert e.value.reason == "stopped" and s.snapshot() is None and s._pending is None
        stp.stopped = True
        with pytest.raises(PortBlocked):
            begin(s, c, g, stop=stp)                                 # STOP no begin
        stp2 = Stop()
        a = begin(s, c, g, stop=stp2); pa = read_manifest_ro(a.job)
        stp2.stopped = True; stp2.stopped = False                    # PULSO set/clear: Modo A NAO detecta (caracterizacao)
        assert s.publish_open_attempt(a, pa) == 1


@with_client
async def test_H13_F11_link_mudou_ou_client_nao_pronto_recusa(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        a = begin(s, c, g); pa = read_manifest_ro(a.job)
        c._closing = True
        with pytest.raises(PortBlocked):
            s.publish_open_attempt(a, pa)
        assert_no_session(s)
        c2 = await mkc()
        a = begin(s, c2, g); pa = read_manifest_ro(a.job)
        c2._conn_gen += 1                                            # link_gen diferente do capturado no begin
        with pytest.raises(PortBlocked):
            s.publish_open_attempt(a, pa)
        assert_no_session(s)


@with_client
async def test_H14_manifesto_divergente_do_binding_ou_ilegivel_nao_publica(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        a = begin(s, c, g, binding=bnd(s, cut_epoch=7))              # binding diz cut 7; DB diz CUT
        with pytest.raises(PortBlocked):
            s.publish_open_attempt(a, read_manifest_ro(a.job))
        assert_no_session(s)
        import sqlite3
        x = sqlite3.connect(ps[0]); x.execute("UPDATE engine_state SET value='0'"); x.commit(); x.close()
        with pytest.raises(PortBlocked) as e:
            await s.open_from_client_async(c, binding=bnd(s), expected_currency="USD", stop=Stop(), origin=g)
        assert e.value.reason == "manifest_unreadable" and s._pending is None
        assert_no_session(s)


@with_client
async def test_H15_worker_recebe_so_o_job_minimo_e_usa_conexao_propria_na_thread(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        seen = {}

        def spy(job):
            seen["job"], seen["tid"] = job, threading.get_ident()
            return read_manifest_ro(job)
        await s.open_from_client_async(c, binding=bnd(s), expected_currency="USD", stop=Stop(), origin=g, _prepare=spy)
        j = seen["job"]
        assert type(j) is Job and seen["tid"] != threading.get_ident()
        assert set(Job.__dataclass_fields__) == {"ticket", "nonce", "origin_id", "path", "db_identity"}
        for forb in ("client", "stop", "loop", "owner"):
            assert not hasattr(j, forb)
        import engine.execution.open_prepare as op
        body = open(op.__file__, encoding="utf-8").read().split('"""', 2)[2]
        assert "check_same_thread" not in body and "probe_intent_schema" not in body and "mode=ro" in body


@with_client
async def test_H16_origem_invalida_ou_fechada_recusa_no_begin(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        with pytest.raises(PortBlocked):
            begin(s, c, object())
        g.close()
        with pytest.raises(PortBlocked):
            begin(s, c, g)
        assert s._pending is None


@with_client
async def test_H17_reconnect_e_reauthorize_entre_begin_e_publish_recusa_por_link(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        a = begin(s, c, g); pa = read_manifest_ro(a.job)
        await c.connect()
        await c.authorize()                                          # volta a ficar READY com epoch/gen novos
        assert c.readiness_state()["ready"] is True
        with pytest.raises(PortBlocked) as e:
            s.publish_open_attempt(a, pa)
        assert e.value.reason == "link_changed" and s.snapshot() is None


@with_client
async def test_H18_open_from_client_sync_invalida_A_mesmo_se_B_ja_foi_revogada(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        a = begin(s, c, g); pa = read_manifest_ro(a.job)
        stpb = Stop()
        s.open_from_client(c, binding=bnd(s), expected_currency="USD", stop=stpb,
                           db_manifest={"db_identity": "db-abc", "cut_epoch": int(CUT), "schema_version": "F16v5"})
        stpb.stopped = True
        assert s.snapshot() is None                                  # B revogada (sem sessao ativa no momento do publish de A)
        with pytest.raises(PortBlocked) as e:
            s.publish_open_attempt(a, pa)
        assert e.value.reason == "attempt_stale"                     # so o hook de invalidacao explica isto


@with_client
async def test_H19_open_legado_mesmo_falho_invalida_a_tentativa_pendente(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()
        a = begin(s, c, g); pa = read_manifest_ro(a.job)
        with pytest.raises(PortBlocked):
            s.open({"authorize": {"is_virtual": 0, "loginid": "X", "currency": "USD"}}, binding=binding(1),
                   expected_currency="USD", db_manifest={})
        with pytest.raises(PortBlocked) as e:
            s.publish_open_attempt(a, pa)
        assert e.value.reason == "attempt_stale" and s.snapshot() is None


# ---- preparador: cleanup fail-closed (matriz equivalente a G17-G24 do guard) ----
import sqlite3
import traceback
import engine.execution.open_prepare as op
from engine.execution.intent_guard import GuardRefused


class _W:
    """Wrapper do handle do preparador. rb: excecao no ROLLBACK; close: excecao DEPOIS de fechar de verdade; body: excecao
    numa leitura (engine_state)."""
    def __init__(self, c, rb=None, close=None, body=None):
        self._c, self._rb, self._close, self._body = c, rb, close, body

    def execute(self, sql, *a):
        if sql == "ROLLBACK" and self._rb is not None:
            raise self._rb
        if self._body is not None and "engine_state" in sql:
            raise self._body
        return self._c.execute(sql, *a)

    @property
    def in_transaction(self):
        return self._c.in_transaction

    def close(self):
        self._c.close()
        if self._close is not None:
            raise self._close

    def __getattr__(self, n):
        return getattr(self._c, n)


def _inject(monkeypatch, **kw):
    box = {}
    real = sqlite3.connect

    def conn(*a, **k):
        box["real"] = real(*a, **k)
        return _W(box["real"], **kw)
    monkeypatch.setattr(op, "_connect", conn)
    return box


def _job(ps, g):
    return Job(object(), 1, g.origin_id, ps[0], "db-abc")


def _fechado(real):
    with pytest.raises(sqlite3.ProgrammingError):
        real.execute("SELECT 1")


def test_P1_rollback_operational_error_nao_emite_prepared(monkeypatch):
    with dbs() as (ps, (g,)):
        box = _inject(monkeypatch, rb=sqlite3.OperationalError("rb"))
        with pytest.raises(GuardRefused) as e:
            op.read_manifest_ro(_job(ps, g))
        assert e.value.reason == "cleanup_failed"
        _fechado(box["real"])


@pytest.mark.parametrize("X", [asyncio.CancelledError, KeyboardInterrupt])
def test_P2_baseexception_no_rollback_propaga_depois_de_fechar(monkeypatch, X):
    with dbs() as (ps, (g,)):
        box = _inject(monkeypatch, rb=X("cleanup"))
        with pytest.raises(X):
            op.read_manifest_ro(_job(ps, g))
        _fechado(box["real"])                                        # o close NAO foi pulado


@pytest.mark.parametrize("rb", [sqlite3.OperationalError("rb"), asyncio.CancelledError("rb"), KeyboardInterrupt("rb")])
@pytest.mark.parametrize("body", [ValueError("original"), asyncio.CancelledError("original"), KeyboardInterrupt("original")])
def test_P3_cleanup_falho_com_excecao_do_corpo_preserva_a_original(monkeypatch, rb, body):
    with dbs() as (ps, (g,)):
        box = _inject(monkeypatch, rb=rb, body=body)
        with pytest.raises(type(body)) as e:
            op.read_manifest_ro(_job(ps, g))
        assert str(e.value) == "original" and e.value.cleanup_failure == "rollback_failed"
        _fechado(box["real"])


@pytest.mark.parametrize("cl", [sqlite3.OperationalError("c"), asyncio.CancelledError("c"), KeyboardInterrupt("c")])
def test_P4_close_que_levanta_sem_corpo_nao_emite_prepared(monkeypatch, cl):
    with dbs() as (ps, (g,)):
        box = _inject(monkeypatch, close=cl)
        exp = GuardRefused if isinstance(cl, Exception) else type(cl)
        with pytest.raises(exp):
            op.read_manifest_ro(_job(ps, g))
        _fechado(box["real"])


@pytest.mark.parametrize("cl", [sqlite3.OperationalError("c"), asyncio.CancelledError("c"), KeyboardInterrupt("c")])
def test_P5_close_que_levanta_com_corpo_preserva_a_original_e_marca_close_unconfirmed(monkeypatch, cl):
    with dbs() as (ps, (g,)):
        _inject(monkeypatch, close=cl, body=ValueError("original"))
        with pytest.raises(ValueError) as e:
            op.read_manifest_ro(_job(ps, g))
        assert str(e.value) == "original" and e.value.cleanup_failure == "close_unconfirmed"


def test_P6_feliz_fecha_o_handle_e_emite_prepared(monkeypatch):
    with dbs() as (ps, (g,)):
        box = _inject(monkeypatch)
        p = op.read_manifest_ro(_job(ps, g))
        assert type(p) is Prepared and p.cut_epoch == int(CUT)
        _fechado(box["real"])


@with_client
async def test_P7_diagnostico_sem_causa_encadeada_nem_payload(mkc, st):
    with dbs() as (ps, (g,)):
        s, c = SessionOwner(), await mkc()

        def falha(job):
            raise RuntimeError("segredo-nao-deve-vazar token=abc123")
        with pytest.raises(PortBlocked) as e:
            await s.open_from_client_async(c, binding=bnd(s), expected_currency="USD", stop=Stop(), origin=g,
                                           _prepare=falha)
        ex = e.value
        txt = "".join(traceback.format_exception(type(ex), ex, ex.__traceback__))
        assert ex.reason == "manifest_unreadable" and ex.diag == "RuntimeError"
        assert ex.__cause__ is None and ex.__suppress_context__ is True
        assert "segredo-nao-deve-vazar" not in txt and "abc123" not in txt and "Prepared" not in txt
        assert str(ex) == "manifest_unreadable"
