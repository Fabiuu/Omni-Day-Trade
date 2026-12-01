"""PROPOSTA offline de OP_STARTUP_READ isolada. Registro tecnico, nao autorizativo. Nao integra BuyPort/owner/composer.
Prova: leitura estrita, DTO imutavel, ro sem escrita, cleanup confirmado antes do retorno, runner com 1 job em voo.
NAO prova autenticidade, ABA, crash-safety nem responsividade."""
import asyncio
import dataclasses
import sqlite3
import threading
import time

import pytest

from engine.execution import startup_read as sr
from engine.execution.buy_latch import install_latch
from engine.execution.executor import install_intent_schema
from engine.execution.intent_guard import GuardRefused
from engine.execution.startup_read import StartupReadRunner, read_startup_state

ID = "db-abc"


def mk(tmp_path, name="s.db", cut="5", wal=False):
    p = str(tmp_path / name)
    c = sqlite3.connect(p, isolation_level=None)
    if wal:
        c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE engine_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    if cut is not None:
        c.execute("INSERT INTO engine_state VALUES ('cut_epoch_signal_id', ?)", (cut,))
    c.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY AUTOINCREMENT, decision_id INTEGER NOT NULL,"
              " contract_id INTEGER, buy_price REAL NOT NULL, epoch_open INTEGER NOT NULL, duration_s INTEGER NOT NULL,"
              " status TEXT NOT NULL DEFAULT 'open')")
    install_intent_schema(c)
    install_latch(c, ID)
    c.close()
    return p


def ext(p):
    return sqlite3.connect(p, isolation_level=None, timeout=0)


def logical(p):
    c = ext(p)
    try:
        return {t: c.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                for t in ("engine_state", "order_intents", "buy_port_inflight", "buy_port_latch")}
    finally:
        c.close()


DIG = "a" * 64


def add_intent(p, key, scope, state, cid=None, **kw):
    f = dict(decision_id=1, proposal_id="p", ask_price=1.0, created_ms=1, order_id=None, settle_profit=None,
             settle_status=None, settle_epoch=None, settle_digest=None)
    f.update(kw)
    c = ext(p)
    c.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms,"
              " state, contract_id, order_id, settle_profit, settle_status, settle_epoch, settle_digest)"
              " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (key, scope, f["decision_id"], f["proposal_id"], f["ask_price"], f["created_ms"], state, cid,
               f["order_id"], f["settle_profit"], f["settle_status"], f["settle_epoch"], f["settle_digest"]))
    c.close()


def add_settled(p, key, scope, cid=11, oid=1, status="won", profit="5", digest=DIG, epoch=100, order_status=None,
                order_kw=None):
    """Terminal 'settled' com a FORMA que Executor.settle grava + linha de orders coerente (decision_id=1)."""
    o = dict(decision_id=1, buy_price=1.0, epoch_open=1, duration_s=60)
    o.update(order_kw or {})
    c = ext(p)
    c.execute("INSERT INTO orders (id, decision_id, contract_id, buy_price, epoch_open, duration_s, status)"
              " VALUES (?,?,?,?,?,?,?)", (oid, o["decision_id"], cid, o["buy_price"], o["epoch_open"], o["duration_s"],
                                          order_status or status))
    c.close()
    add_intent(p, key, scope, "settled", cid, order_id=oid, settle_profit=profit, settle_status=status,
               settle_epoch=epoch, settle_digest=digest)


@pytest.mark.parametrize("wal", [False, True])
def test_S1_limpo_dto_e_conteudo_logico_pos_reabertura(tmp_path, wal):
    p = mk(tmp_path, wal=wal)
    before = logical(p)
    s = read_startup_state(p, ID)
    assert (s.latch_state, s.db_identity, s.cut_epoch, s.schema_version) == ("clear", ID, 5, "F16v5")
    assert (s.intents_total, s.intents_terminal, s.intents_open, s.inconsistencies) == (0, 0, (), ())
    assert (s.inflight_reserved, s.inflight_sending, s.inflight_ended) == (0, 0, 0) and s.blocked is False
    assert logical(p) == before                              # conteudo logico (nao hash do arquivo) igual
    assert read_startup_state(p, ID) == s                    # reabertura devolve o mesmo DTO
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.cut_epoch = 9


def test_S2_latched_bloqueia(tmp_path):
    p = mk(tmp_path)
    c = ext(p)
    c.execute("UPDATE buy_port_latch SET state='latched', reason='x'")
    c.close()
    s = read_startup_state(p, ID)
    assert s.latch_state == "latched" and s.blocked is True


@pytest.mark.parametrize("st", ["intent", "unknown", "bought_unrecorded", "bought"])
def test_S3_qualquer_estado_nao_terminal_bloqueia(tmp_path, st):
    p = mk(tmp_path)
    add_intent(p, "k1", "sc1", st)
    s = read_startup_state(p, ID)
    assert s.intents_open == ((st, 1),) and s.blocked is True


def test_S4_terminal_valido_so_com_forma_completa_F16(tmp_path):
    p = mk(tmp_path)
    add_settled(p, "k1", "sc1")
    add_intent(p, "k2", "sc1", "resolved_no_buy")
    s = read_startup_state(p, ID)
    assert (s.intents_total, s.intents_terminal, s.inconsistencies, s.blocked) == (2, 2, (), False)


@pytest.mark.parametrize("kw", [
    dict(profit="x"), dict(profit="05"), dict(profit="1e3"), dict(profit="5.0"), dict(profit="99999999999"),
    dict(digest=None), dict(digest="A" * 64), dict(digest="a" * 63), dict(status="open"),
    dict(status="won", profit="-1"), dict(status="lost", profit="3"), dict(order_status="lost"),
    dict(epoch=0), dict(profit=None)])
def test_S4b_settled_sem_prova_ou_incoerente_bloqueia(tmp_path, kw):
    p = mk(tmp_path)
    try:
        add_settled(p, "k1", "sc1", **kw)
    except sqlite3.IntegrityError:
        pytest.skip("o schema ja recusa")
    try:
        s = read_startup_state(p, ID)
    except GuardRefused as e:
        assert e.reason == "intent_row_invalid"              # epoch=0 / campo invalido: recusa
        return
    assert s.inconsistencies == ("settled_not_verifiable",) and s.blocked is True


def test_S4c_settled_so_com_contract_forma_rearm_nao_e_verificavel(tmp_path):
    p = mk(tmp_path)
    add_intent(p, "k1", "sc1", "settled", 11)               # forma gravada por buy_latch.rearm (sem order/settle)
    s = read_startup_state(p, ID)
    assert s.inconsistencies == ("settled_not_verifiable",) and s.blocked is True


def test_S4d_settled_sem_linha_em_orders_bloqueia(tmp_path):
    p = mk(tmp_path)
    add_intent(p, "k1", "sc1", "settled", 11, order_id=7, settle_profit="5", settle_status="won", settle_epoch=1,
               settle_digest=DIG)
    assert "settled_not_verifiable" in read_startup_state(p, ID).inconsistencies


def test_S4e_epoch_nulo_e_valido_como_no_executor(tmp_path):
    p = mk(tmp_path)
    add_settled(p, "k1", "sc1", epoch=None)                  # Executor grava settle_epoch=NULL sem sell_time/expiry
    assert read_startup_state(p, ID).blocked is False


@pytest.mark.parametrize("kw", [dict(decision_id=-9), dict(decision_id=0), dict(proposal_id=""), dict(ask_price=-1.0),
                                dict(ask_price=0.0), dict(ask_price=float("inf")), dict(created_ms=-2),
                                dict(created_ms=0)])
@pytest.mark.parametrize("st", ["resolved_no_buy", "intent"])
def test_S4f_campos_essenciais_invalidos_recusam(tmp_path, kw, st):
    p = mk(tmp_path)
    add_intent(p, "k1", "sc1", st, **kw)
    with pytest.raises(GuardRefused) as e:
        read_startup_state(p, ID)
    assert e.value.reason == "intent_row_invalid"


def test_S4g_repro_do_dev_A_settled_cid11_campos_absurdos(tmp_path):
    p = mk(tmp_path)
    add_intent(p, "k1", "sc1", "settled", 11, decision_id=-9, proposal_id="", ask_price=-1, created_ms=-2)
    with pytest.raises(GuardRefused):
        read_startup_state(p, ID)


def test_S4h_no_buy_com_contract_ou_settle_bloqueia(tmp_path):
    p = mk(tmp_path)
    add_intent(p, "k1", "sc1", "resolved_no_buy", 12)
    assert read_startup_state(p, ID).inconsistencies == ("no_buy_with_contract_or_settle_fields",)
    p2 = mk(tmp_path, name="b.db")
    add_intent(p2, "k1", "sc1", "resolved_no_buy", settle_digest=DIG)
    assert read_startup_state(p2, ID).blocked is True


def test_S4i_legado_ask_zero_so_com_proposal_legacy(tmp_path):
    p = mk(tmp_path)
    add_intent(p, "k1", "sc1", "bought", 11, proposal_id="legacy", ask_price=0.0, order_id=1)
    assert read_startup_state(p, ID).intents_open == (("bought", 1),)


def test_S5_inflight_aberto_em_intent_terminal_e_latch_orfao(tmp_path):
    p = mk(tmp_path)
    add_intent(p, "k1", "sc1", "resolved_no_buy")
    # grava via a funcao permitida do proprio writer (so para montar o cenario)
    from engine.execution.buy_latch import InflightWriter
    c = ext(p)
    iw = InflightWriter(c)
    iw.insert_reserved("k1", "uid")
    c.execute("UPDATE buy_port_latch SET state='latched', reason='r', intent_key='ghost'")
    c.close()
    s = read_startup_state(p, ID)
    assert s.inflight_reserved == 1
    assert {"inflight_open_on_terminal_intent", "latch_intent_missing"} <= set(s.inconsistencies) and s.blocked


def test_S6_linha_invalida_ou_schema_ilegivel_recusa(tmp_path):
    p = mk(tmp_path)
    c = ext(p)
    c.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state,"
              " contract_id) VALUES ('k','s',1,'p',1,1,'intent','abc')")          # afinidade INTEGER aceita texto
    c.close()
    with pytest.raises(GuardRefused) as e:
        read_startup_state(p, ID)
    assert e.value.reason == "intent_row_invalid"
    p2 = mk(tmp_path, name="b.db")
    c = ext(p2)
    c.execute("DROP TABLE order_intents")
    c.execute("CREATE TABLE order_intents (idempotency_key TEXT PRIMARY KEY, scope TEXT, decision_id INTEGER,"
              " proposal_id TEXT, ask_price REAL, created_ms INTEGER, state TEXT, contract_id INTEGER, order_id INTEGER,"
              " settle_profit TEXT, settle_status TEXT, settle_epoch INTEGER, settle_digest TEXT)")
    c.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state)"
              " VALUES ('k','s',1,'p',1,1,'estado_novo')")
    c.close()
    with pytest.raises(GuardRefused) as e:                   # estado desconhecido NAO vira "vazio" nem "aberto ignorado"
        read_startup_state(p2, ID)
    assert e.value.reason in ("intent_schema_invalid",) or e.value.reason.startswith("latch:")


@pytest.mark.parametrize("sql", ["DELETE FROM buy_port_latch", "UPDATE buy_port_latch SET db_identity='outro'",
                                 "DELETE FROM engine_state", "UPDATE engine_state SET value='0'"])
def test_S7_latch_ou_cut_invalido_recusa(tmp_path, sql):
    p = mk(tmp_path)
    c = ext(p)
    c.execute(sql)
    c.close()
    with pytest.raises(GuardRefused):
        read_startup_state(p, ID)


def test_S8_caminho_invalido_ou_inexistente(tmp_path):
    for bad in (None, "", ":memory:", str(tmp_path / "nao_existe.db"), "file:x"):
        with pytest.raises(GuardRefused):
            read_startup_state(bad, ID)
    p = mk(tmp_path)
    with pytest.raises(GuardRefused):
        read_startup_state(p, "")


class Spy:
    """Proxy da conexao: registra SQL e thread; falhas injetaveis."""
    def __init__(self, real, log, fail_rollback=False, fail_close=None):
        self.r, self.log, self.fr, self.fc = real, log, fail_rollback, fail_close
        log["tid_open"] = threading.get_ident()

    def execute(self, sql, *a):
        self.log.setdefault("sql", []).append(sql.split()[0].upper())
        if sql == "ROLLBACK" and self.fr:
            raise sqlite3.OperationalError("boom")
        return self.r.execute(sql, *a)

    @property
    def in_transaction(self):
        return self.r.in_transaction

    def close(self):
        self.log["tid_close"] = threading.get_ident()
        self.log["closed"] = True
        self.r.close()
        if self.fc is not None:
            raise self.fc


def spy_connect(monkeypatch, log, **kw):
    real = sqlite3.connect
    monkeypatch.setattr(sr, "_connect", lambda *a, **k: Spy(real(*a, **k), log, **kw))


def test_S9_so_leitura_e_handle_na_mesma_thread(tmp_path, monkeypatch):
    p = mk(tmp_path)
    log = {}
    spy_connect(monkeypatch, log)
    read_startup_state(p, ID)
    assert set(log["sql"]) <= {"PRAGMA", "BEGIN", "SELECT", "ROLLBACK"} and log["closed"] is True
    assert log["tid_open"] == log["tid_close"]


def test_S10_ro_nao_consegue_escrever(tmp_path):
    p = mk(tmp_path)
    import urllib.parse  # noqa: F401
    from pathlib import Path
    c = sqlite3.connect(Path(p).as_uri() + "?mode=ro", uri=True, isolation_level=None)
    with pytest.raises(sqlite3.OperationalError):
        c.execute("UPDATE engine_state SET value='9'")
    c.close()


@pytest.mark.parametrize("kw,code", [({"fail_rollback": True}, "rollback_failed"),
                                     ({"fail_close": sqlite3.OperationalError("c")}, "close_unconfirmed")])
def test_S11_cleanup_falho_nao_emite_dto(tmp_path, monkeypatch, kw, code):
    p = mk(tmp_path)
    log = {}
    spy_connect(monkeypatch, log, **kw)
    with pytest.raises(GuardRefused) as e:
        read_startup_state(p, ID)
    assert e.value.reason == "cleanup_failed" and e.value.cleanup_failure == code and log["closed"] is True


def test_S12_cleanup_falho_com_erro_do_corpo_preserva_original(tmp_path, monkeypatch):
    p = mk(tmp_path, cut=None)
    log = {}
    spy_connect(monkeypatch, log, fail_close=sqlite3.OperationalError("c"))
    with pytest.raises(GuardRefused) as e:
        read_startup_state(p, ID)
    assert e.value.reason == "cut_row_missing" and e.value.cleanup_failure == "close_unconfirmed"


def test_S13_cancelamento_no_close_propaga_depois_de_fechar(tmp_path, monkeypatch):
    p = mk(tmp_path)
    log = {}
    spy_connect(monkeypatch, log, fail_close=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        read_startup_state(p, ID)
    assert log["closed"] is True


def test_S14_arquivo_trocado_durante_a_leitura(tmp_path, monkeypatch):
    p = mk(tmp_path)
    seq = iter([(1, 1), (1, 2)])
    monkeypatch.setattr(sr, "_stat_key", lambda path: next(seq))
    with pytest.raises(GuardRefused) as e:
        read_startup_state(p, ID)
    assert e.value.reason == "file_changed_during_read"


def run(coro):
    return asyncio.run(coro)


def test_S15_runner_le_em_outra_thread(tmp_path):
    p = mk(tmp_path)
    seen = {}

    def rd(path, ident):
        seen["tid"] = threading.get_ident()
        return read_startup_state(path, ident)

    async def go():
        r = StartupReadRunner(_read=rd)
        s = await r.read(p, ID)
        return s, r
    s, r = run(go())
    assert s.blocked is False and seen["tid"] != threading.get_ident()
    assert r.idle


def test_S16_cancel_com_worker_retido_nao_perde_o_job_e_nao_grava(tmp_path):
    p = mk(tmp_path)
    before = logical(p)
    entered, release = threading.Event(), threading.Event()

    def rd(path, ident):
        entered.set()
        assert release.wait(5)
        return read_startup_state(path, ident)

    async def go():
        r = StartupReadRunner(_read=rd)
        t = asyncio.ensure_future(r.read(p, ID))
        while not entered.is_set():
            await asyncio.sleep(0.005)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        assert r.idle is False                                # referencia ao job mantida apos o cancel
        with pytest.raises(GuardRefused) as e:
            await r.read(p, ID)                               # proximo read so apos o termino
        assert e.value.reason == "read_in_flight"
        release.set()
        for _ in range(400):
            if r.idle:
                break
            await asyncio.sleep(0.005)
        assert r.idle
        s = await r.read(p, ID)                               # liberado de forma deterministica
        return s
    s = run(go())
    assert s.blocked is False and logical(p) == before        # nenhum latch/incidente de BUY por read cancelado


def test_S17_cleanup_pendente_envenena_o_runner(tmp_path, monkeypatch):
    p = mk(tmp_path)
    log = {}
    spy_connect(monkeypatch, log, fail_close=sqlite3.OperationalError("c"))

    async def go():
        r = StartupReadRunner()
        with pytest.raises(GuardRefused) as e:
            await r.read(p, ID)
        assert e.value.reason == "cleanup_failed"
        with pytest.raises(GuardRefused) as e2:
            await r.read(p, ID)
        assert e2.value.reason == "cleanup_pending"
    run(go())


def test_S18_erro_do_read_volta_como_excecao_e_libera(tmp_path):
    p = mk(tmp_path, cut=None)

    async def go():
        r = StartupReadRunner()
        with pytest.raises(GuardRefused) as e:
            await r.read(p, ID)
        assert e.value.reason == "cut_row_missing"
        for _ in range(200):
            if r.idle:
                break
            await asyncio.sleep(0.005)
        assert r.idle
    run(go())


def test_S19_protocolo_inflight_alterado_recusa(tmp_path):
    p = mk(tmp_path)
    c = ext(p)
    c.execute("DROP TABLE buy_port_inflight")
    c.close()
    with pytest.raises(GuardRefused) as e:
        read_startup_state(p, ID)
    assert e.value.reason.startswith("latch:inflight_")
    p2 = mk(tmp_path, name="t.db")
    c = ext(p2)
    names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'buy_port_guard_%'")]
    c.execute(f"DROP TRIGGER {names[0]}")
    c.close()
    with pytest.raises(GuardRefused):
        read_startup_state(p2, ID)


def test_S20_abre_sempre_mode_ro(tmp_path, monkeypatch):
    p = mk(tmp_path)
    uris = []
    real = sqlite3.connect
    monkeypatch.setattr(sr, "_connect", lambda u, *a, **k: (uris.append(u), real(u, *a, **k))[1])
    read_startup_state(p, ID)
    assert len(uris) == 1 and uris[0].endswith("?mode=ro")


def test_S21_inflight_sending_e_contado_e_bloqueia(tmp_path):
    from engine.execution.buy_latch import InflightWriter
    p = mk(tmp_path)
    add_intent(p, "k1", "sc1", "intent")
    c = ext(p)
    iw = InflightWriter(c)
    iw.insert_reserved("k1", "uid")
    assert iw.begin("k1", "uid")
    c.close()
    s = read_startup_state(p, ID)
    assert (s.inflight_reserved, s.inflight_sending, s.intents_open) == (0, 1, (("intent", 1),)) and s.blocked


class Boom(BaseException):
    """Imita Cancelled/KeyboardInterrupt no cleanup sem derrubar o pytest."""


class SpyBefore(Spy):
    """Falha no close ANTES de fechar o handle real (o handle fica aberto) e/ou no rollback."""
    def close(self):
        self.log["tid_close"] = threading.get_ident()
        self.log["close_called"] = True
        raise self.fc


def spy_before(monkeypatch, log, exc, rollback=None):
    real = sqlite3.connect
    monkeypatch.setattr(sr, "_connect", lambda *a, **k: SpyBefore(real(*a, **k), log, fail_rollback=bool(rollback),
                                                                  fail_close=exc))


def test_S22_base_exception_no_close_sem_corpo_leva_o_codigo(tmp_path, monkeypatch):
    p = mk(tmp_path)
    log = {}
    spy_before(monkeypatch, log, Boom())
    with pytest.raises(Boom) as e:
        read_startup_state(p, ID)
    assert e.value.cleanup_failure == "close_unconfirmed" and log["close_called"]


def test_S23_runner_real_cancel_no_close_envenena(tmp_path, monkeypatch):
    p = mk(tmp_path)
    spy_before(monkeypatch, {}, Boom())

    async def go():
        r = StartupReadRunner()
        with pytest.raises(Boom):
            await r.read(p, ID)
        assert r._poisoned is True
        with pytest.raises(GuardRefused) as e:
            await r.read(p, ID)
        assert e.value.reason == "cleanup_pending"
    run(go())


def test_S24_waiter_cancelado_e_cleanup_falho_depois_envenena(tmp_path, monkeypatch):
    p = mk(tmp_path)
    spy_before(monkeypatch, {}, Boom())
    entered, release = threading.Event(), threading.Event()

    def rd(path, ident):
        entered.set()
        assert release.wait(5)
        return read_startup_state(path, ident)

    async def go():
        r = StartupReadRunner(_read=rd)
        t = asyncio.ensure_future(r.read(p, ID))
        while not entered.is_set():
            await asyncio.sleep(0.005)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        release.set()
        for _ in range(400):
            if r.idle:
                break
            await asyncio.sleep(0.005)
        assert r.idle and r._poisoned is True                 # waiter ja cancelado; o cleanup falho veio depois
        with pytest.raises(GuardRefused) as e:
            await r.read(p, ID)
        assert e.value.reason == "cleanup_pending"
    run(go())


def test_S25_loop_alheio_e_admissao_concorrente(tmp_path):
    p = mk(tmp_path)
    entered, release = threading.Event(), threading.Event()
    calls = []

    def rd(path, ident):
        calls.append(1)
        entered.set()
        assert release.wait(5)
        return read_startup_state(path, ident)

    r = StartupReadRunner(_read=rd)
    out = []

    def other():
        try:
            asyncio.run(r.read(p, ID))
            out.append("ok")
        except GuardRefused as e:
            out.append(e.reason)

    main = threading.Thread(target=lambda: out.append(asyncio.run(r.read(p, ID)) and "main_ok"))
    main.start()
    assert entered.wait(5)
    ths = [threading.Thread(target=other) for _ in range(8)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(5)
    assert len(calls) == 1 and out == ["foreign_loop"] * 8     # so um job; nenhum outro loop/thread passa
    release.set()
    main.join(5)
    assert out[-1] == "main_ok" and len(calls) == 1


def test_S26_thread_start_falha_sem_job_fantasma(tmp_path, monkeypatch):
    p = mk(tmp_path)

    async def go():
        r = StartupReadRunner()
        real = threading.Thread.start
        monkeypatch.setattr(threading.Thread, "start", lambda self: (_ for _ in ()).throw(RuntimeError("no thread")))
        with pytest.raises(GuardRefused) as e:
            await r.read(p, ID)
        assert e.value.reason == "thread_start_failed" and r._job is None and r.idle
        monkeypatch.setattr(threading.Thread, "start", real)
        s = await r.read(p, ID)                               # nao ficou preso em read_in_flight
        assert s.blocked is False
        assert isinstance(r._job.thread, threading.Thread)    # job guarda a Thread (referencia nao se perde)
    run(go())


def test_S27_base_exception_no_rollback_sem_corpo_leva_o_codigo(tmp_path, monkeypatch):
    p = mk(tmp_path)
    log = {}
    real = sqlite3.connect

    class RB(Spy):
        def execute(self, sql, *a):
            if sql == "ROLLBACK":
                raise Boom()
            return self.r.execute(sql, *a)
    monkeypatch.setattr(sr, "_connect", lambda *a, **k: RB(real(*a, **k), log))
    with pytest.raises(Boom) as e:
        read_startup_state(p, ID)
    assert e.value.cleanup_failure == "rollback_failed" and log["closed"] is True      # close ainda rodou


@pytest.mark.parametrize("ok", [dict(decision_id=999), dict(buy_price=-10), dict(buy_price=0), dict(duration_s=-4),
                                dict(duration_s=0), dict(duration_s=86401), dict(epoch_open=0),
                                dict(buy_price=float("inf"))])
def test_S28_ordem_incoerente_com_a_intent_bloqueia_ou_recusa(tmp_path, ok):
    p = mk(tmp_path)
    add_settled(p, "k1", "sc1", order_kw=ok)
    try:
        s = read_startup_state(p, ID)
    except GuardRefused as e:                                  # forma impossivel de orders: recusa (S35 cobre sem intents)
        assert e.reason == "order_row_invalid"
        return
    assert "settled_not_verifiable" in s.inconsistencies and s.blocked is True


def test_S28b_repro_dev_A_update_orders_depois_do_fixture(tmp_path):
    p = mk(tmp_path)
    add_settled(p, "k1", "sc1")
    assert read_startup_state(p, ID).blocked is False
    c = ext(p)
    c.execute("UPDATE orders SET decision_id=999, buy_price=-10, duration_s=-4")
    c.close()
    with pytest.raises(GuardRefused) as e:
        read_startup_state(p, ID)
    assert e.value.reason == "order_row_invalid"
    c = ext(p)
    c.execute("UPDATE orders SET buy_price=1, duration_s=60")   # so decision_id divergente (999 != 1)
    c.close()
    s = read_startup_state(p, ID)
    assert "settled_not_verifiable" in s.inconsistencies and s.blocked is True


def test_S29_ordem_duplicada_por_contract_ou_open_divergente(tmp_path):
    p = mk(tmp_path)
    add_settled(p, "k1", "sc1")
    c = ext(p)
    c.execute("INSERT INTO orders (decision_id, contract_id, buy_price, epoch_open, duration_s, status)"
              " VALUES (1, 11, 1, 1, 60, 'won')")           # 2a ordem para o mesmo contract_id
    c.close()
    assert read_startup_state(p, ID).blocked is True
    p2 = mk(tmp_path, name="o.db")
    add_settled(p2, "k1", "sc1", order_status="open")       # ordem segue 'open' enquanto a intent diz settled
    assert read_startup_state(p2, ID).inconsistencies == ("settled_not_verifiable",)
    p3 = mk(tmp_path, name="orf.db")
    add_settled(p3, "k1", "sc1")
    c = ext(p3)
    c.execute("DELETE FROM orders")                           # ordem orfa/ausente
    c.close()
    assert read_startup_state(p3, ID).blocked is True


def test_S30_duas_intents_com_o_mesmo_contract_bloqueiam(tmp_path):
    p = mk(tmp_path)
    add_settled(p, "k1", "sc1")
    add_intent(p, "k2", "sc2", "resolved_no_buy", 11)       # mesmo contract_id em outra intent
    s = read_startup_state(p, ID)
    assert "settled_not_verifiable" in s.inconsistencies and s.blocked


def test_S31_thread_start_baseexception_propaga_e_zera_job(tmp_path, monkeypatch):
    p = mk(tmp_path)

    async def go():
        r = StartupReadRunner()
        real = threading.Thread.start
        monkeypatch.setattr(threading.Thread, "start", lambda self: (_ for _ in ()).throw(Boom()))
        with pytest.raises(Boom):                             # NAO vira GuardRefused
            await r.read(p, ID)
        assert r._job is None and r.idle
        monkeypatch.setattr(threading.Thread, "start", real)
        assert (await r.read(p, ID)).blocked is False
    run(go())


def test_S32_envenenamento_ocorre_sob_lock_e_antes_de_done(tmp_path, monkeypatch):
    p = mk(tmp_path)
    spy_before(monkeypatch, {}, Boom())
    seen = {}

    class R(StartupReadRunner):
        @property
        def _poisoned(self):
            return self.__dict__.get("_p", False)

        @_poisoned.setter
        def _poisoned(self, v):
            if v:
                seen["locked"] = self._lock.locked()                       # lock tomado NO momento da escrita
                seen["done"] = self._job.done.is_set() if self._job else None  # done ainda nao setado
            self.__dict__["_p"] = v
    r = R()

    async def go():
        with pytest.raises(Boom):
            await r.read(p, ID)
        assert seen == {"locked": True, "done": False} and r._job.done.is_set()
    run(go())


def add_order(p, did=1, cid=123, bp=1.0, eo=1, dur=60, st="open", oid=None):
    c = ext(p)
    c.execute("INSERT INTO orders (id, decision_id, contract_id, buy_price, epoch_open, duration_s, status)"
              " VALUES (?,?,?,?,?,?,?)", (oid, did, cid, bp, eo, dur, st))
    c.close()


def test_S33_repro_dev_A_sem_intents_ordem_open_orfa_bloqueia(tmp_path):
    p = mk(tmp_path)
    assert read_startup_state(p, ID).blocked is False          # base: sem intents e sem orders
    add_order(p)
    s = read_startup_state(p, ID)
    assert (s.intents_total, s.inconsistencies, s.blocked) == (0, ("order_orphan_or_multi_linked",), True)


@pytest.mark.parametrize("st", ["won", "lost", "sold", "error"])
def test_S34_historico_terminal_orfao_bloqueia_conservador(tmp_path, st):
    p = mk(tmp_path)
    add_order(p, st=st)
    assert read_startup_state(p, ID).inconsistencies == ("order_orphan_or_multi_linked",)


@pytest.mark.parametrize("kw", [dict(st="aberta"), dict(st=None), dict(bp=-10), dict(bp=0), dict(bp=float("inf")),
                                dict(dur=-4), dict(dur=0), dict(dur=86401), dict(eo=0), dict(did=0), dict(did=-1),
                                dict(cid=0), dict(cid=-5)])
def test_S35_ordem_com_forma_ou_estado_desconhecido_recusa_sem_intents(tmp_path, kw):
    p = mk(tmp_path)
    try:
        add_order(p, **kw)
    except sqlite3.IntegrityError:
        pytest.skip("o schema ja recusa")
    with pytest.raises(GuardRefused) as e:
        read_startup_state(p, ID)
    assert e.value.reason == "order_row_invalid"


def test_S35b_decision_id_ou_buy_price_texto_recusa(tmp_path):
    p = mk(tmp_path)
    c = ext(p)
    c.execute("INSERT INTO orders (decision_id, contract_id, buy_price, epoch_open, duration_s, status)"
              " VALUES ('x', 5, 'y', 1, 60, 'open')")        # afinidade aceita texto
    c.close()
    with pytest.raises(GuardRefused) as e:
        read_startup_state(p, ID)
    assert e.value.reason == "order_row_invalid"


def test_S36_terminal_e_no_buy_coexistindo_com_ordem_orfa_de_outro_cid(tmp_path):
    p = mk(tmp_path)
    add_settled(p, "k1", "sc1", cid=11, oid=1)
    add_intent(p, "k2", "sc2", "resolved_no_buy")
    assert read_startup_state(p, ID).blocked is False
    add_order(p, cid=77, oid=2, st="open")
    s = read_startup_state(p, ID)
    assert s.inconsistencies == ("order_orphan_or_multi_linked",) and s.blocked is True
    p2 = mk(tmp_path, name="b.db")
    add_intent(p2, "k1", "sc1", "resolved_no_buy")
    add_order(p2, cid=88, oid=1, st="won")
    assert read_startup_state(p2, ID).blocked is True


def test_S37_intent_aponta_ordem_inexistente_ou_de_outra_decisao_ou_cid(tmp_path):
    p = mk(tmp_path)
    add_intent(p, "k1", "sc1", "bought", 11, order_id=5)       # ordem 5 nao existe
    assert "order_link_inconsistent" in read_startup_state(p, ID).inconsistencies
    p2 = mk(tmp_path, name="b.db")
    add_order(p2, did=9, cid=11, oid=1)
    add_intent(p2, "k1", "sc1", "bought", 11, order_id=1)      # decision_id 1 != 9
    assert "order_link_inconsistent" in read_startup_state(p2, ID).inconsistencies
    p3 = mk(tmp_path, name="c.db")
    add_order(p3, did=1, cid=12, oid=1)
    add_intent(p3, "k1", "sc1", "bought", 11, order_id=1)      # contract 11 != 12
    assert "order_link_inconsistent" in read_startup_state(p3, ID).inconsistencies


def test_S38_duas_intents_para_a_mesma_ordem_bloqueiam(tmp_path):
    p = mk(tmp_path)
    add_order(p, did=1, cid=11, oid=1)
    add_intent(p, "k1", "sc1", "bought", 11, order_id=1)
    add_intent(p, "k2", "sc2", "bought", 11, order_id=1)
    assert "order_orphan_or_multi_linked" in read_startup_state(p, ID).inconsistencies
