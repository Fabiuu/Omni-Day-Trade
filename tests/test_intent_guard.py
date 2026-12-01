"""PROTOTIPO OFFLINE do IntentDbGuard (lote 2). Registro tecnico, nao autorizativo. Nada aqui integra owner/BuyPort/rearm.
Prova so: handle criado pelo guard, BEGIN do guard, leitura estrita na mesma transacao, timeout 0, vinculo por stat.
NAO prova autenticidade, ABA, nem responsividade do loop."""
import asyncio
import os
import shutil
import sqlite3
import threading
import time

import pytest

from engine.execution import intent_guard as ig
from engine.execution.buy_latch import install_latch
from engine.execution.executor import install_intent_schema
from engine.execution.intent_guard import GuardRefused, IntentDbGuard, read_cut_strict

ID = "db-abc"


def mk(tmp_path, name="g.db", cut="5", ident=ID, wal=False):
    p = str(tmp_path / name)
    c = sqlite3.connect(p, isolation_level=None)
    if wal:
        c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE engine_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    if cut is not None:
        c.execute("INSERT INTO engine_state VALUES ('cut_epoch_signal_id', ?)", (cut,))
    install_intent_schema(c)
    install_latch(c, ident)
    c.close()
    return p


def ext(p):
    return sqlite3.connect(p, isolation_level=None, timeout=0)


def test_G1_leitura_na_transacao_do_guard_sem_escrever(tmp_path):
    p = mk(tmp_path)
    g = IntentDbGuard(p)
    with g.transaction(db_identity=ID) as tx:
        s = tx.snap
        assert (s.latch_state, s.db_identity, s.cut_epoch, s.schema_version) == ("clear", ID, 5, "F16v5")
        assert g._conn.in_transaction is True
    assert g._conn.in_transaction is False
    assert g._conn.total_changes == 0                       # nada gravado (sem probe mutante)
    with pytest.raises(GuardRefused):
        tx.snap                                             # valor opaco morre com a transacao
    assert not hasattr(tx, "execute") and not hasattr(tx, "commit") and not hasattr(tx, "rollback")
    g.close()


@pytest.mark.parametrize("bad", [None, "0", "-1", "01", "1.0", " 1", "1\n", "\u0661", "abc", "", "1" * 19])
def test_G2_cut_estrito_sem_fallback(tmp_path, bad):
    p = mk(tmp_path, cut=bad)
    c = ext(p)
    c.execute("CREATE TABLE signals (id INTEGER)")
    c.execute("INSERT INTO signals VALUES (7)")
    from engine.ops.cut_epoch import read_cut_signal_id
    if bad is None or bad in ("abc", ""):
        assert read_cut_signal_id(c) == 7                   # o leitor geral cai no fallback; o guard NAO
    c.close()
    g = IntentDbGuard(p)
    with pytest.raises(GuardRefused):
        with g.transaction(db_identity=ID):
            pass
    assert g._conn.in_transaction is False
    g.close()


def test_G3_latch_e_ddl_do_intent(tmp_path):
    p = mk(tmp_path)
    g = IntentDbGuard(p)
    with pytest.raises(GuardRefused) as e:
        with g.transaction(db_identity="db-outro"):
            pass
    assert "latch" in e.value.reason
    c = ext(p)
    c.execute("CREATE TRIGGER x BEFORE INSERT ON order_intents BEGIN SELECT 1; END")
    with pytest.raises(GuardRefused) as e:
        with g.transaction(db_identity=ID):
            pass
    assert e.value.reason == "intent_schema_invalid"
    c.execute("DROP TRIGGER x")
    c.execute("DROP TABLE buy_port_latch")
    with pytest.raises(GuardRefused):
        with g.transaction(db_identity=ID):
            pass
    c.close(); g.close()


def test_G4_nao_usa_probe_nem_check_same_thread_false():
    src = open(ig.__file__, encoding="utf-8").read()
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    body = code.split('"""', 2)[2]                          # fora do docstring
    assert "probe_intent_schema" not in body and "check_same_thread" not in body
    assert "busy_timeout = 0" in body and "mode=rw" in body


@pytest.mark.parametrize("wal", [True, False])
def test_G5_writer_ocupado_falha_com_timeout_0(tmp_path, wal):
    p = mk(tmp_path, wal=wal)
    g = IntentDbGuard(p)
    w = ext(p)
    w.execute("BEGIN IMMEDIATE")
    t0 = time.monotonic()
    with pytest.raises(GuardRefused) as e:
        with g.transaction(db_identity=ID):
            pass
    assert e.value.reason == "db_busy_or_unavailable" and time.monotonic() - t0 < 0.5      # sem espera de 5 s
    assert g._conn.in_transaction is False
    if wal:
        r = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        assert r.execute("SELECT count(*) FROM engine_state").fetchone()[0] == 1           # leitura externa segue (WAL)
        r.close()
    w.execute("ROLLBACK"); w.close()
    with g.transaction(db_identity=ID) as tx:                # liberado: volta a funcionar (sem estado preso)
        assert tx.snap.cut_epoch == 5
    g.close()


def test_G6_arquivo_trocado_no_mesmo_caminho_depois_da_abertura(tmp_path):
    p = mk(tmp_path)
    twin = mk(tmp_path, name="twin.db")                      # latch, cut e DDL IDENTICOS, outro arquivo
    g = IntentDbGuard(p)
    with g.transaction(db_identity=ID):
        pass
    os.replace(twin, p)                                       # caminho agora aponta ao arquivo novo; handle, ao velho
    with pytest.raises(GuardRefused) as e:
        with g.transaction(db_identity=ID):
            pass
    assert e.value.reason == "file_replaced"
    assert g._conn.in_transaction is False
    g.close()


def test_G7_sem_cache_dml_externo_aparece(tmp_path):
    p = mk(tmp_path)
    g = IntentDbGuard(p)
    c = ext(p)
    c.execute("UPDATE engine_state SET value='9' WHERE key='cut_epoch_signal_id'")
    with g.transaction(db_identity=ID) as tx:
        assert tx.snap.cut_epoch == 9                         # relido a cada transacao
    c.execute("UPDATE buy_port_latch SET db_identity='db-x'")
    with pytest.raises(GuardRefused):
        with g.transaction(db_identity=ID):
            pass
    c.close(); g.close()


@pytest.mark.parametrize("exc", [KeyboardInterrupt, asyncio.CancelledError, ValueError])
def test_G8_baseexception_rollback_e_repropaga(tmp_path, exc):
    p = mk(tmp_path)
    g = IntentDbGuard(p)
    with pytest.raises(exc):
        with g.transaction(db_identity=ID):
            raise exc()
    assert g._conn.in_transaction is False and g._in_tx is False
    with g.transaction(db_identity=ID):
        pass
    g.close()
    with pytest.raises(GuardRefused):
        with g.transaction(db_identity=ID):
            pass


def test_G9_reentrada_e_outra_thread(tmp_path):
    p = mk(tmp_path)
    g = IntentDbGuard(p)
    with g.transaction(db_identity=ID):
        with pytest.raises(GuardRefused) as e:
            with g.transaction(db_identity=ID):
                pass
        assert e.value.reason == "transaction_active"
        assert g._conn.in_transaction is True                 # a recusa interna NAO derrubou a transacao externa
    out = []

    def other():
        for f in (lambda: g.transaction(db_identity=ID).__enter__(), g.close):
            try:
                f()
            except GuardRefused as exc:
                out.append(exc.reason)
    t = threading.Thread(target=other); t.start(); t.join()
    assert out == ["wrong_thread", "wrong_thread"]
    g.close()


def test_G10_caminho_invalido_e_nao_cria(tmp_path):
    real = mk(tmp_path)
    for bad in (None, 5, "", ":memory:", "file:x.db", real + "?a=1", "a\x00b", str(tmp_path), str(tmp_path / "nao.db")):
        with pytest.raises(GuardRefused):
            IntentDbGuard(bad)
    assert not (tmp_path / "nao.db").exists()
    ln = tmp_path / "ln.db"; ln.symlink_to(real)
    with pytest.raises(GuardRefused):
        IntentDbGuard(str(ln))
    d = tmp_path / "dlink"; d.symlink_to(tmp_path)
    with pytest.raises(GuardRefused):
        IntentDbGuard(str(d / "g.db"))


def test_G11_caracteres_de_uri_abrem_o_arquivo_certo(tmp_path):
    decoy = mk(tmp_path, name="x y.db", ident="db-decoy")
    alvo = mk(tmp_path, name="x%20y.db", ident=ID)
    g = IntentDbGuard(alvo)
    with g.transaction(db_identity=ID):
        pass
    g.close()
    for nome in ("a#b.db", "q%3Fw.db", "\u00e9\u00e7 \u00e3.db", "100%.db"):
        pth = mk(tmp_path, name=nome)
        g = IntentDbGuard(pth)
        with g.transaction(db_identity=ID) as tx:
            assert tx.snap.cut_epoch == 5
        g.close()
    assert decoy                                              # o decoy existe e NAO foi o aberto (identidade diferente)


def test_G12_inode_zero_recusa(tmp_path, monkeypatch):
    p = mk(tmp_path)
    real = os.stat

    def fake(path, *a, **k):
        r = real(path, *a, **k)
        class F:
            st_ino = 0
            def __getattr__(self, n):
                return getattr(r, n)
        return F()
    monkeypatch.setattr(ig.os, "stat", fake)
    with pytest.raises(GuardRefused) as e:
        IntentDbGuard(p)
    assert e.value.reason == "inode_unavailable"


def test_G13_troca_durante_a_abertura_recusa(tmp_path, monkeypatch):
    p = mk(tmp_path)
    twin = mk(tmp_path, name="twin.db")
    n = {"i": 0}
    real = ig._stat_key

    def k(path):
        n["i"] += 1
        if n["i"] == 2:                                       # entre pre e pos da abertura
            os.replace(twin, p)
        return real(path)
    monkeypatch.setattr(ig, "_stat_key", k)
    with pytest.raises(GuardRefused) as e:
        IntentDbGuard(p)
    assert e.value.reason == "file_changed_during_open"


def test_G14_sync_sem_await_e_sem_commit_exposto():
    import inspect
    assert not inspect.iscoroutinefunction(IntentDbGuard.transaction)
    assert not hasattr(IntentDbGuard, "commit") and not hasattr(IntentDbGuard, "execute")


def test_G15_troca_durante_o_begin_recusa(tmp_path, monkeypatch):
    p = mk(tmp_path)
    twin = mk(tmp_path, name="twin.db")
    g = IntentDbGuard(p)
    n = {"i": 0}
    real = ig._stat_key

    def k(path):
        n["i"] += 1
        if n["i"] == 2:                                       # 1a chamada: antes do BEGIN; 2a: depois do BEGIN
            os.replace(twin, p)
        return real(path)
    monkeypatch.setattr(ig, "_stat_key", k)
    with pytest.raises(GuardRefused) as e:
        with g.transaction(db_identity=ID):
            pass
    assert e.value.reason == "file_replaced" and g._conn.in_transaction is False
    g.close()


def test_G16_arquivo_removido_depois_do_stat_nao_e_recriado(tmp_path, monkeypatch):
    p = mk(tmp_path)
    real = ig._stat_key
    n = {"i": 0}

    def k(path):
        r = real(path)
        n["i"] += 1
        if n["i"] == 1:
            os.remove(path)                                   # some entre o stat e o connect
        return r
    monkeypatch.setattr(ig, "_stat_key", k)
    with pytest.raises(GuardRefused) as e:
        IntentDbGuard(p)
    assert e.value.reason == "open_failed" and not os.path.exists(p)      # mode=rw: nunca cria


class _RbFail:
    """Wrapper do handle: ROLLBACK levanta OperationalError; o resto delega ao handle real."""
    def __init__(self, c, rb=None, close=None):
        self._c, self._rb, self._close = c, rb, close

    def execute(self, sql, *a):
        if sql == "ROLLBACK":
            raise (self._rb or sqlite3.OperationalError("rollback boom"))
        return self._c.execute(sql, *a)

    @property
    def in_transaction(self):
        return self._c.in_transaction

    def close(self):
        self._c.close()                                        # fecha de verdade (nada fica usavel)
        if self._close is not None:
            raise self._close

    def __getattr__(self, n):
        return getattr(self._c, n)


def test_G17_rollback_falha_com_corpo_normal_fecha_e_levanta(tmp_path):
    p = mk(tmp_path)
    g = IntentDbGuard(p)
    real = g._conn
    g._conn = _RbFail(real)
    with pytest.raises(GuardRefused) as e:
        with g.transaction(db_identity=ID):
            pass
    assert e.value.reason == "rollback_failed" and g._closed is True and g._in_tx is False
    with pytest.raises(sqlite3.ProgrammingError):
        real.execute("SELECT 1")                               # handle real realmente fechado
    with pytest.raises(GuardRefused) as e2:
        with g.transaction(db_identity=ID):
            pass
    assert e2.value.reason == "closed"


@pytest.mark.parametrize("exc", [ValueError, KeyboardInterrupt, asyncio.CancelledError])
def test_G18_rollback_falha_preserva_excecao_original(tmp_path, exc):
    p = mk(tmp_path)
    g = IntentDbGuard(p)
    real = g._conn
    g._conn = _RbFail(real)
    with pytest.raises(exc):
        with g.transaction(db_identity=ID):
            raise exc("original")
    assert g._closed is True and g.last_failure == "rollback_failed"
    with pytest.raises(sqlite3.ProgrammingError):
        real.execute("SELECT 1")


def test_G19_falha_de_validacao_com_rollback_falho_preserva_a_recusa(tmp_path):
    p = mk(tmp_path)
    g = IntentDbGuard(p)
    g._conn = _RbFail(g._conn)
    with pytest.raises(GuardRefused) as e:
        with g.transaction(db_identity="db-outro"):
            pass
    assert e.value.reason.startswith("latch:") and g._closed is True      # nao vira rollback_failed


@pytest.mark.parametrize("exc", [None, ValueError, KeyboardInterrupt, asyncio.CancelledError])
def test_G20_close_dentro_do_contexto_nao_mascara_o_corpo(tmp_path, exc):
    p = mk(tmp_path)
    g = IntentDbGuard(p)
    if exc is None:
        with g.transaction(db_identity=ID):
            g.close()
    else:
        with pytest.raises(exc):
            with g.transaction(db_identity=ID):
                g.close()
                raise exc("original")
    assert g._closed is True and g._in_tx is False and g.last_failure is None


BASES = [asyncio.CancelledError, KeyboardInterrupt]


def _estado_limpo(g, real):
    assert g._closed is True and g._in_tx is False and g.last_failure == "rollback_failed"
    with pytest.raises(sqlite3.ProgrammingError):
        real.execute("SELECT 1")                               # nenhum handle usavel
    with pytest.raises(GuardRefused) as e:
        with g.transaction(db_identity=ID):
            pass
    assert e.value.reason == "closed"                          # guard nao reutilizavel


@pytest.mark.parametrize("X", BASES)
def test_G21_baseexception_no_rollback_sem_excecao_do_corpo_propaga_depois_de_descartar(tmp_path, X):
    g = IntentDbGuard(mk(tmp_path))
    real = g._conn
    g._conn = _RbFail(real, rb=X("cleanup"))
    with pytest.raises(X):                                     # cancelamento NUNCA vira sucesso
        with g.transaction(db_identity=ID):
            pass
    _estado_limpo(g, real)


@pytest.mark.parametrize("X", BASES)
@pytest.mark.parametrize("body", [ValueError, asyncio.CancelledError, KeyboardInterrupt])
def test_G22_baseexception_no_rollback_com_excecao_do_corpo_preserva_a_original(tmp_path, X, body):
    g = IntentDbGuard(mk(tmp_path))
    real = g._conn
    g._conn = _RbFail(real, rb=X("cleanup"))
    with pytest.raises(body) as e:
        with g.transaction(db_identity=ID):
            raise body("original")
    assert str(e.value) == "original"
    _estado_limpo(g, real)


def test_G23_close_que_levanta_baseexception_nao_substitui_o_original(tmp_path):
    g = IntentDbGuard(mk(tmp_path))
    real = g._conn
    g._conn = _RbFail(real, close=KeyboardInterrupt("close"))
    with pytest.raises(ValueError) as e:
        with g.transaction(db_identity=ID):
            raise ValueError("original")
    assert str(e.value) == "original"
    assert g._closed is True and g._in_tx is False and g.close_confirmed is False   # nao afirma fechamento confirmado
    # sem excecao do corpo: rollback falha (OperationalError) + close levanta BaseException => a BaseException propaga
    g2 = IntentDbGuard(mk(tmp_path, name="g2.db"))
    real2 = g2._conn
    g2._conn = _RbFail(real2, close=asyncio.CancelledError("close"))
    with pytest.raises(asyncio.CancelledError):
        with g2.transaction(db_identity=ID):
            pass
    assert g2._closed is True and g2._in_tx is False and g2.close_confirmed is False


def test_G24_close_publico_marca_estado_antes_e_nao_engole_baseexception(tmp_path):
    g = IntentDbGuard(mk(tmp_path))
    g._conn = _RbFail(g._conn, close=asyncio.CancelledError("close"))
    with pytest.raises(asyncio.CancelledError):
        g.close()
    assert g._closed is True and g.close_confirmed is False
    g.close()                                                  # idempotente
    with pytest.raises(GuardRefused):
        with g.transaction(db_identity=ID):
            pass
    g3 = IntentDbGuard(mk(tmp_path, name="g3.db"))
    g3.close()
    assert g3.close_confirmed is True
