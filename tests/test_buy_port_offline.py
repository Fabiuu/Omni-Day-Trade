"""PROTOTIPO OFFLINE da BuyPort: atravessa a porta prototipo (nao a producao, que nao tem porta habilitada) com transporte
FAKE que registra chamadas. Prova: 0 buy em cada falha prevista. NAO prova producao, sessao autenticada nem o Executor."""
import asyncio
import sqlite3

import pytest

from engine.application import composer
from engine.application.composer import plan_recovery, purchase_gate
from engine.execution.buy_port import (AmbiguousBuy, BuyPort, OfflineTransport, PortBlocked, SessionOwner,
                                       offline_port)
from engine.execution.buy_latch import install_latch
from engine.execution.executor import install_intent_schema, pending_intents

MAN = {"cut_epoch": 1762630759, "db_identity": "db-abc", "schema_version": "f16"}


def binding(gen=1, **kw):
    b = {"local_account_key": "acc-1", "broker_account_id": "VRTC1234", "is_virtual": True, "environment": "demo",
         "currency": "USD", "broker": "deriv", "db_identity": "db-abc", "cut_epoch": 1762630759,
         "schema_version": "f16", "broker_session_generation": gen}
    b.update(kw)
    return b


AUTH = {"authorize": {"is_virtual": 1, "loginid": "VRTC1234", "currency": "USD"}}
REQ = {"decision_id": 7, "stake": 1.0, "max_cost": 1.05, "contract_type": "CALL", "symbol": "R_100",
       "duration_s": 300, "currency": "USD"}


class T(OfflineTransport):
    def __init__(self):
        self.buys, self.props, self.on_proposal, self.on_buy = 0, 0, None, None
        self.ask, self.cid = 1.0, 555

    async def proposal(self, params):
        self.props += 1
        if self.on_proposal:
            self.on_proposal()
        return {"proposal": {"id": "p1", "ask_price": self.ask}}

    async def buy(self, pid, price):
        self.buys += 1
        if self.on_buy:
            return self.on_buy()
        return {"buy": {"contract_id": self.cid}}

    async def portfolio(self):
        return {"portfolio": {"contracts": []}}


class Stop:
    stopped = False


def provider_for(db):
    def prov():
        r = sqlite3.connect(db).execute("SELECT db_identity, cut_epoch, schema_version FROM buyport_manifest").fetchone()
        return {"db_identity": r[0], "cut_epoch": r[1], "schema_version": r[2]}
    return prov


def mk(tmp_path, name="p.db", **kw):
    db = str(tmp_path / name)
    c = sqlite3.connect(db)
    install_intent_schema(c)
    install_latch(c, "db-abc")
    c.execute("CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY, ts INTEGER, kind TEXT, payload TEXT)")
    c.execute("CREATE TABLE buyport_manifest (db_identity TEXT, cut_epoch INTEGER, schema_version TEXT)")
    c.execute("INSERT INTO buyport_manifest VALUES('db-abc', 1762630759, 'f16')")
    c.commit()
    s, t, st = SessionOwner(), T(), Stop()
    s.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    kw.setdefault("db_manifest_provider", provider_for(db))
    port = offline_port(require_fenced=False, session=s, transport=t, stop=st, intent_db_path=db, **kw)
    return port, s, t, st, c


def run(coro):
    return asyncio.run(coro)


def states(c):
    return [r[0] for r in c.execute("SELECT state FROM order_intents").fetchall()]


def test_caminho_feliz_um_buy_e_intent_bought_ativa(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    r = run(port.buy(REQ))
    assert r["contract_id"] == 555 and t.buys == 1 and states(c) == ["bought"]      # bought segue ativa ate settlement
    with pytest.raises(PortBlocked) as e:
        run(port.buy(dict(REQ, decision_id=8)))
    assert e.value.reason == "pending_intents" and t.buys == 1                       # outras pendencias bloqueiam


def test_producao_incapaz_de_construir_porta_habilitada(tmp_path):
    db = str(tmp_path / "x.db"); c = sqlite3.connect(db); install_intent_schema(c); c.commit()
    s, st = SessionOwner(), Stop()
    class Real:                                # nao e OfflineTransport (como DerivClient)
        async def call(self, r): raise AssertionError("rede")
    with pytest.raises(TypeError):
        offline_port(require_fenced=False, session=s, transport=Real(), stop=st, intent_db_path=db, db_manifest_provider=lambda: {})
    with pytest.raises(PortBlocked):
        BuyPort(session=s, transport=T(), stop=st, intent_db_path=db, max_age_s=5, clock=lambda: 0, db_manifest_provider=lambda: {})   # sem capacidade


def test_sessao_nao_verificada_real_moeda_binding_geracao():
    s = SessionOwner()
    for auth, b, cur in [({"authorize": {"is_virtual": 0, "loginid": "CR1", "currency": "USD"}}, binding(broker_account_id="CR1"), "USD"),
                         ({"authorize": {"is_virtual": True, "loginid": "VRTC1234", "currency": "USD"}}, binding(), "USD"),
                         ({"authorize": {"is_virtual": 1, "loginid": "VRTC1234", "currency": "EUR"}}, binding(), "USD"),
                         (AUTH, binding(gen=9), "USD"), (AUTH, binding(broker_account_id="VRTC9999"), "USD"),
                         (AUTH, binding(is_virtual=1), "USD"), ({}, binding(), "USD"), (None, binding(), "USD")]:
        with pytest.raises(PortBlocked):
            s.open(auth, binding=b, expected_currency=cur, db_manifest=MAN)
        assert s.snapshot() is None


@pytest.mark.parametrize("mut", [{"decision_id": True}, {"stake": 0}, {"stake": True}, {"stake": float("nan")},
                                 {"max_cost": 0.5}, {"contract_type": "x"}, {"duration_s": 0}, {"duration_s": 119}, {"duration_s": 61}, {"currency": "EUR"}])
def test_request_invalido_ou_moeda_divergente_zero_proposal_zero_buy(tmp_path, mut):
    port, s, t, st, c = mk(tmp_path)
    with pytest.raises(PortBlocked):
        run(port.buy(dict(REQ, **mut)))
    assert t.props == 0 and t.buys == 0 and states(c) == []


def test_stop_antes_e_entre_awaits(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    st.stopped = True
    with pytest.raises(PortBlocked):
        run(port.buy(REQ))
    assert t.props == 0 and t.buys == 0
    st.stopped = False
    t.on_proposal = lambda: setattr(st, "stopped", True)               # STOP durante o await da proposta
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "stopped" and t.buys == 0 and states(c) == []   # antes da reserva: nada gravado


def test_stop_ilegivel_e_fail_closed(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    port._stop = object()                                               # sem atributo stopped
    with pytest.raises(PortBlocked):
        run(port.buy(REQ))
    port._stop = type("S", (), {"stopped": 0})()                        # nao e False exato
    with pytest.raises(PortBlocked):
        run(port.buy(REQ))
    assert t.buys == 0


def test_troca_de_sessao_durante_proposta_invalida(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    t.on_proposal = s.invalidate
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "session_changed" and t.buys == 0
    t.on_proposal = None                                                # nova sessao com nova geracao: snapshot antigo nao vale
    s.open(AUTH, binding=binding(gen=3), expected_currency="USD", db_manifest=MAN)
    assert run(port.buy(REQ))["contract_id"] == 555 and t.buys == 1


def test_proposta_expirada_e_custo_acima_do_aprovado(tmp_path):
    clk = [0.0]
    port, s, t, st, c = mk(tmp_path, clock=lambda: clk[0], max_age_s=5)
    # o relogio avanca entre a reserva e o gate final: proposta expirada, sem buy
    orig = port._reserve
    def reserve_and_age(*a):
        k = orig(*a); clk[0] += 10; return k
    port._reserve = reserve_and_age
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "proposal_expired" and t.buys == 0 and states(c) == ["resolved_no_buy"]
    t.ask = 9.0
    port._reserve = orig
    with pytest.raises(PortBlocked) as e:
        run(port.buy(dict(REQ, decision_id=9)))
    assert e.value.reason == "proposal_invalid_or_over_cost" and t.buys == 0


def test_stop_ou_troca_depois_da_reserva_anula_intent_sem_buy(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    orig = port._reserve
    port._reserve = lambda *a: (lambda k: (setattr(st, "stopped", True), k)[1])(orig(*a))
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "stopped" and t.buys == 0 and states(c) == ["resolved_no_buy"]
    st.stopped = False                                                   # intent anulada nao bloqueia a proxima
    port._reserve = orig
    assert run(port.buy(dict(REQ, decision_id=8)))["contract_id"] == 555


def test_reserva_falha_ou_pendencia_zero_buy(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    c.execute("INSERT INTO order_intents VALUES('k','other',1,'p',1.0,1,'unknown',NULL,NULL,NULL,NULL,NULL,NULL)")
    c.commit()
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "pending_intents" and t.buys == 0           # pendencia de OUTRO escopo tambem bloqueia
    c.execute("DROP TABLE order_intents"); c.commit()
    with pytest.raises(PortBlocked):
        run(port.buy(REQ))
    assert t.buys == 0


def test_timeout_ambiguo_mantem_intent_sem_retry(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    def boom():
        raise asyncio.TimeoutError()
    t.on_buy = boom
    with pytest.raises(AmbiguousBuy):
        run(port.buy(REQ))
    assert t.buys == 1 and states(c) == ["unknown"]
    t.on_buy = None
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))                                               # nenhum retry de buy
    assert e.value.reason == "pending_intents" and t.buys == 1


def test_resposta_de_buy_invalida_e_morte_apos_aceitacao(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    t.on_buy = lambda: {"buy": {"contract_id": "x"}}
    with pytest.raises(AmbiguousBuy):
        run(port.buy(REQ))
    assert states(c) == ["unknown"]
    # morte entre aceitacao do broker e commit: o UPDATE final falha, a intent segue ativa
    c.execute("UPDATE order_intents SET state='resolved_no_buy'"); c.commit()
    t.on_buy = None
    port._mark = lambda *a, **k: False
    with pytest.raises(AmbiguousBuy) as e:
        run(port.buy(dict(REQ, decision_id=11)))
    assert e.value.reason == "commit_after_accept_failed" and e.value.contract_id == 555
    assert states(c)[-1] == "intent"                                     # durable e ativa => bloqueia novas compras
    with pytest.raises(PortBlocked):
        run(port.buy(dict(REQ, decision_id=12)))


def test_cancelamento_durante_buy_mantem_intent(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    async def go():
        async def slow(pid, price):
            t.buys += 1
            await asyncio.sleep(10)
        t.buy = slow
        task = asyncio.create_task(port.buy(REQ))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(AmbiguousBuy):
            await task
    run(go())
    assert t.buys == 1 and states(c) == ["unknown"]


def test_duas_compras_concorrentes_serializadas_um_buy(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    async def go():
        return await asyncio.gather(port.buy(REQ), port.buy(dict(REQ, decision_id=8)), return_exceptions=True)
    r = run(go())
    assert t.buys == 1 and sum(isinstance(x, dict) for x in r) == 1
    assert sum(isinstance(x, PortBlocked) for x in r) == 1


def test_portfolio_readonly_exige_sessao(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    assert run(port.read_portfolio())["result"]["portfolio"]["contracts"] == []
    s.invalidate()
    with pytest.raises(PortBlocked):
        run(port.read_portfolio())
    assert t.buys == 0


def test_D_agregador_pendencia_bloqueia_plan_recovery_e_gate(tmp_path):
    """Teste de AGREGADOR/GATE PURO (nao atravessa a fronteira real): pendencia => bloqueio informativo."""
    port, s, t, st, c = mk(tmp_path)
    t.on_buy = lambda: (_ for _ in ()).throw(asyncio.TimeoutError())
    with pytest.raises(AmbiguousBuy):
        run(port.buy(REQ))
    plan = plan_recovery(str(tmp_path / "p.db"))
    assert plan["pending"] == 1 and plan["pending_blocks_purchases"] is True and plan["auto_resolution"] is False
    assert plan["items"][0]["state"] == "unknown" and "contract" not in str(plan["items"][0]).replace("has_contract_id", "")
    ok, reasons = purchase_gate({"schema": composer.INTENT_SCHEMA_VERSION, "pending_intents": 1}, released=True)
    assert ok is False and "pending_intents_unreconciled" in reasons
    assert plan_recovery(str(tmp_path / "inexistente_dir" / "x.db"))["pending_blocks_purchases"] is True


def test_duracao_nao_multipla_de_60_rejeitada_antes_do_proposal_e_300_vira_5m(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    for d in (119, 61, 1):
        with pytest.raises(PortBlocked):
            run(port.buy(dict(REQ, duration_s=d)))
    assert t.props == 0 and t.buys == 0
    seen = {}
    orig = t.proposal
    async def spy(params):
        seen.update(params); return await orig(params)
    t.proposal = spy
    run(port.buy(REQ))
    assert seen["duration"] == 5 and seen["duration_unit"] == "m"


def test_delete_de_outra_conexao_durante_o_envio_e_abortado_pelo_gatilho_do_protocolo(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    seen = {}
    def wipe():
        d = sqlite3.connect(str(tmp_path / "p.db"), timeout=0.2)
        try:
            d.execute("DELETE FROM order_intents")
        except sqlite3.IntegrityError as exc:
            seen["abort"] = str(exc)
        finally:
            d.close()
        return {"buy": {"contract_id": 555}}
    t.on_buy = wipe
    assert run(port.buy(REQ))["contract_id"] == 555
    assert seen["abort"] == "buy_port_inflight_sending" and states(c) == ["bought"]


def test_gatilho_dropado_durante_o_envio_janela_residual_detectada_so_depois_e_latcha(tmp_path):
    """CARACTERIZACAO: quem tem acesso ao DB dropa o gatilho e apaga a intent durante o await; o write acontece, e so o
    pos-write (rowcount do commit + protocolo) detecta: incidente + latch fail-closed."""
    port, s, t, st, c = mk(tmp_path)
    def sabotage():
        d = sqlite3.connect(str(tmp_path / "p.db"), timeout=0.2)
        for n in ("buy_port_guard_intent_del", "buy_port_guard_intent_upd", "buy_port_guard_intent_ins"):
            d.execute(f"DROP TRIGGER {n}")
        d.execute("DELETE FROM order_intents"); d.commit(); d.close()
        return {"buy": {"contract_id": 555}}
    t.on_buy = sabotage
    with pytest.raises(AmbiguousBuy) as e:
        run(port.buy(REQ))
    assert e.value.reason == "commit_after_accept_failed" and t.buys == 1
    assert c.execute("SELECT state FROM buy_port_latch").fetchone()[0] == "latched"


def test_update_de_outra_conexao_durante_o_envio_e_abortado_e_intent_nao_e_corrompida(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    seen = {}
    def corrupt():
        d = sqlite3.connect(str(tmp_path / "p.db"), timeout=0.2)
        try:
            d.execute("UPDATE order_intents SET state='unknown'")
        except sqlite3.IntegrityError as exc:
            seen["abort"] = str(exc)
        finally:
            d.close()
        return {"buy": {"contract_id": 555}}
    t.on_buy = corrupt
    assert run(port.buy(REQ))["contract_id"] == 555
    assert seen["abort"] == "buy_port_inflight_sending" and states(c) == ["bought"]


def test_read_portfolio_revalida_depois_do_await_e_devolve_binding(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    r = run(port.read_portfolio())
    assert r["generation"] == 1 and r["scope"].startswith("demo:") and r["result"]["portfolio"]["contracts"] == []
    async def evil():
        s.invalidate()
        return {"portfolio": {"contracts": [{"contract_id": 1}]}}
    t.portfolio = evil
    with pytest.raises(PortBlocked) as e:
        run(port.read_portfolio())
    assert e.value.reason == "session_changed"                              # nunca evidencia fora do binding


@pytest.mark.parametrize("bad", [float("inf"), 0, -1, True, None, float("nan")])
def test_ttl_e_timeouts_finitos_positivos(tmp_path, bad):
    for i, k in enumerate(("max_age_s", "proposal_timeout_s", "buy_timeout_s")):
        with pytest.raises(PortBlocked):
            mk(tmp_path, name=f"t{i}.db", **{k: bad})


def test_relogio_nao_finito_bloqueia_e_salto_grande_expira(tmp_path):
    clk = [0.0]
    port, s, t, st, c = mk(tmp_path, clock=lambda: clk[0], max_age_s=5)
    orig = port._reserve
    port._reserve = lambda *a: (lambda k: (clk.__setitem__(0, 1e6), k)[1])(orig(*a))
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "proposal_expired" and t.buys == 0
    clk[0] = float("nan"); port._reserve = orig
    with pytest.raises(PortBlocked):
        run(port.buy(dict(REQ, decision_id=9)))
    assert t.buys == 0


def test_manifesto_do_db_confrontado_com_binding_antes_da_reserva(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    c.execute("UPDATE buyport_manifest SET db_identity='db-substituido'"); c.commit()
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "db_manifest_mismatch" and t.buys == 0 and states(c) == []
    c.execute("UPDATE buyport_manifest SET db_identity='db-abc', cut_epoch=1"); c.commit()
    with pytest.raises(PortBlocked):
        run(port.buy(REQ))
    port._manifest = lambda: (_ for _ in ()).throw(sqlite3.Error("x"))
    with pytest.raises(PortBlocked):
        run(port.buy(REQ))
    assert t.buys == 0
    snap = s.snapshot()
    assert snap.db_identity == "db-abc" and snap.cut_epoch == 1762630759 and snap.schema_version == "f16"
    assert "acc-1" not in str(snap)                                          # local_account_key so por hash


def test_duas_portas_duas_conexoes_begin_immediate_garante_um_buy(tmp_path):
    p1, s1, t1, st1, c = mk(tmp_path)
    s2, t2 = SessionOwner(), T()
    s2.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    p2 = offline_port(require_fenced=False, session=s2, transport=t2, stop=Stop(), intent_db_path=str(tmp_path / "p.db"),
                      db_manifest_provider=provider_for(str(tmp_path / "p.db")))
    async def go():
        return await asyncio.gather(p1.buy(REQ), p2.buy(dict(REQ, decision_id=8)), return_exceptions=True)
    r = run(go())
    assert t1.buys + t2.buys == 1 and sum(isinstance(x, dict) for x in r) == 1
    assert sum(isinstance(x, PortBlocked) for x in r) == 1


def test_transporte_que_nunca_termina_tem_timeout(tmp_path):
    port, s, t, st, c = mk(tmp_path, proposal_timeout_s=0.05, buy_timeout_s=0.05)
    async def hang(*a):
        await asyncio.sleep(30)
    t.proposal = hang
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "proposal_timeout" and states(c) == [] and t.buys == 0
    t.proposal = T.proposal.__get__(t)
    t.buy = hang
    with pytest.raises(AmbiguousBuy):
        run(port.buy(REQ))
    assert states(c) == ["unknown"]                                         # timeout do buy: ambiguo, sem retry
    async def hang_pf():
        await asyncio.sleep(30)
    t.portfolio = hang_pf
    with pytest.raises(PortBlocked):
        run(port.read_portfolio())                                          # leitura read-only tambem tem timeout


def _sched(port, fn):
    orig = port._reserve
    def wrapped(*a):
        k = orig(*a)
        asyncio.get_running_loop().call_soon(fn)      # callback no event loop, nao mutacao sincrona
        return k
    port._reserve = wrapped


def test_stop_agendado_no_loop_entre_gate_final_e_envio_zero_buy(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    _sched(port, lambda: setattr(st, "stopped", True))
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "stopped" and t.buys == 0 and states(c) == ["resolved_no_buy"]   # nao unknown


def test_invalidacao_de_sessao_agendada_no_loop_zero_buy(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    _sched(port, s.invalidate)
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "session_changed" and t.buys == 0 and states(c) == ["resolved_no_buy"]


def test_cancelamento_antes_de_entrar_no_transporte_nao_e_unknown(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    async def go():
        orig = port._reserve
        task_box = {}
        def wrapped(*a):
            k = orig(*a)
            asyncio.get_running_loop().call_soon(task_box["t"].cancel)
            return k
        port._reserve = wrapped
        task_box["t"] = asyncio.ensure_future(port.buy(REQ))
        with pytest.raises((PortBlocked, asyncio.CancelledError)):
            await task_box["t"]
    run(go())
    assert t.buys == 0 and states(c) in (["resolved_no_buy"], [])


def test_latch_duravel_quando_intent_removida_com_gatilhos_dropados_sobrevive_e_restart_bloqueia(tmp_path):
    from engine.execution.buy_latch import RearmRefused
    port, s, t, st, c = mk(tmp_path)
    def wipe():
        d = sqlite3.connect(str(tmp_path / "p.db"), timeout=0.2)
        for n in ("buy_port_guard_intent_del", "buy_port_guard_intent_upd", "buy_port_guard_intent_ins"):
            d.execute(f"DROP TRIGGER {n}")                          # acesso ao DB: o protocolo e quebrado de proposito
        d.execute("DELETE FROM order_intents"); d.commit(); d.close()
        return {"buy": {"contract_id": 555}}
    t.on_buy = wipe
    with pytest.raises(AmbiguousBuy):
        run(port.buy(REQ))
    t.on_buy = None
    assert states(c) == []                                      # ledger vazio: so o latch protege
    assert c.execute("SELECT state FROM buy_port_latch").fetchone()[0] == "latched"   # DURAVEL
    with pytest.raises(PortBlocked) as e:
        run(port.buy(dict(REQ, decision_id=9)))
    assert e.value.reason == "port_latched" and t.buys == 1
    s2, t2 = SessionOwner(), T()
    s2.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    with pytest.raises(PortBlocked) as e:                       # restart: protocolo quebrado + latch => partida bloqueada
        offline_port(require_fenced=False, session=s2, transport=t2, stop=Stop(), intent_db_path=str(tmp_path / "p.db"),
                     db_manifest_provider=provider_for(str(tmp_path / "p.db")))
    assert e.value.reason == "latch_unreadable" and t2.buys == 0
    for bad in ("operador conferiu portfolio e ledger", {"intent_key": "x"}, None):
        with pytest.raises(RearmRefused) as e:
            port.rearm_durable(bad)
        assert e.value.reason == "evidence_not_typed"
    assert c.execute("SELECT state FROM buy_port_latch").fetchone()[0] == "latched"


def test_transporte_que_engole_cancelled_error_nao_e_deadline_duro(tmp_path):
    """Documenta o limite: wait_for so limita transporte cooperativo. NAO afirma deadline duro."""
    port, s, t, st, c = mk(tmp_path, buy_timeout_s=0.05)
    async def stubborn(pid, price):
        t.buys += 1
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            await asyncio.sleep(0.3)                           # engole e prolonga
            raise
    t.buy = stubborn
    import time as _t
    t0 = _t.monotonic()
    with pytest.raises(AmbiguousBuy):
        run(port.buy(REQ))
    assert _t.monotonic() - t0 >= 0.3 and states(c) == ["unknown"]
