"""Recusa de sessao do provedor (decisao do Driver, commit separado pos-v14):
code sanitizado registrado, contadores SEPARADOS do flap, escada de cooldown
persistida 5/15/30 min com teto de 3 recusas/24h -> latch. RateLimit/429/
Challenge seguem com latch IMEDIATO (nunca contornar limite de uso/CAPTCHA).
"""
import asyncio
import json
import os
import sqlite3

import pytest

from engine.data.stream.core import ReconnectBudget, TickValidator
from engine.data.stream.supervisor import (SessionRefusalBudget, StreamLatched,
                                           StreamSupervisor,
                                           TransientDisconnect,
                                           _sanitize_error_code)
from engine.data.stream.wiring import _PersistedRefusalBudget

NOW = 1_700_000_000


class FakeClock:
    def __init__(self):
        self.t = float(NOW)

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class FakeConn:
    def __init__(self, script, clock=None):
        self.script = list(script)
        self.sent = []
        self.closed = False
        self.clock = clock

    async def send(self, data):
        self.sent.append(json.loads(data))

    async def recv(self, timeout_s):
        await asyncio.sleep(0)
        if self.clock is not None:
            self.clock.advance(1)
        if not self.script:
            if self.closed:
                raise TransientDisconnect("socket_closed")
            raise asyncio.TimeoutError()
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return json.dumps(item) if isinstance(item, dict) else item

    async def close(self):
        self.closed = True


def err(code):
    return {"error": {"code": code, "message": "detalhe externo"}}


def make_sup(conns, clock, **kw):
    it = iter(conns)

    async def factory():
        return next(it)

    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)
        clock.advance(s)

    sup = StreamSupervisor(factory, clock=lambda: int(clock()), monotonic=clock,
                           sleep=fake_sleep, **kw)
    return sup, sleeps


def test_sanitize_error_code():
    assert _sanitize_error_code("RateLimit") == "RateLimit"
    assert _sanitize_error_code("Bad Code!<script>") == "BadCodescript"
    assert _sanitize_error_code(None) == "unknown"
    assert _sanitize_error_code("") == "unknown"
    assert len(_sanitize_error_code("A" * 200)) == 64


def test_escada_5_15_teto_3_recusas_por_dia():
    # Teto de 3 RECUSAS/24h: a 3a recusa JA trava, sem 4a tentativa.
    b = SessionRefusalBudget()
    assert b.record(NOW) == 300
    assert b.record(NOW + 301) == 900
    assert b.record(NOW + 1202) == -1  # 3a recusa: latch (latch_until = NOW+86400)
    assert b.record(NOW + 3603) == -1  # latched enquanto a janela nao desliza
    # Janela de 24h deslizou: o latch do teto reabre sozinho com 5 min.
    assert b.record(NOW + 86400 + 3604) == 300


def test_recusa_separada_do_flap_com_escada_e_latch():
    clock = FakeClock()
    conns = [FakeConn([err("WrongResponse")], clock) for _ in range(3)]
    flap = ReconnectBudget(max_attempts=3, window_s=600)
    refusal = SessionRefusalBudget()
    sup, sleeps = make_sup(conns, clock, budget=flap, refusal_budget=refusal)
    with pytest.raises(StreamLatched) as exc:
        asyncio.run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert exc.value.reason == "session_refused_latch:WrongResponse"
    assert sup.phase == "latched"
    assert sleeps == [300, 900]  # escada propria; a 3a recusa ja trava
    assert flap.state.get("attempts", 0) == 0  # flap budget INTOCADO
    assert len(refusal.state["refusals"]) == 3  # janela movel (v15)
    assert sup.stats["rejected"] == 3
    assert sup.stats["last_provider_error"] == "WrongResponse"
    assert all(c.closed for c in conns)


def test_ratelimit_latch_imediato_sem_escada():
    clock = FakeClock()
    conn = FakeConn([err("RateLimit")], clock)
    refusal = SessionRefusalBudget()
    sup, sleeps = make_sup([conn], clock, refusal_budget=refusal)
    with pytest.raises(StreamLatched) as exc:
        asyncio.run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert exc.value.reason == "provider_latch:RateLimit"
    assert refusal.state.get("count", 0) == 0 and sleeps == []
    assert sup.stats["last_provider_error"] == "RateLimit"


def test_code_sanitizado_na_recusa():
    # Code sujo sanitizado ("BadCodeb") NAO esta na allowlist de transitorias
    # (v15): desconhecido = LATCH na hora, sem consumir a escada.
    clock = FakeClock()
    conns = [FakeConn([err("Bad Code!<b>")], clock),
             FakeConn([err("RateLimit")], clock)]
    sup, sleeps = make_sup(conns, clock, refusal_budget=SessionRefusalBudget())
    with pytest.raises(StreamLatched) as exc:
        asyncio.run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert exc.value.reason == "session_refused_latch:BadCodeb"
    assert sleeps == []  # desconhecido NAO ganha retry
    assert sup.stats["last_provider_error"] == "BadCodeb"
    assert conns[1].sent == []  # segunda conexao nem aberta


def test_retomada_honra_cooldown_duravel():
    # Processo NOVO com estado persistido em cooldown: o run() espera o
    # restante (status 'wait') em vez de tentar na hora; depois segue normal.
    clock = FakeClock()
    refusal = SessionRefusalBudget()
    refusal.record(int(clock()))  # 300s de cooldown registrados
    clock.advance(100)  # restam 200s
    conns = [FakeConn([err("WrongResponse")], clock) for _ in range(2)]
    sup, sleeps = make_sup(conns, clock, refusal_budget=refusal)
    with pytest.raises(StreamLatched):
        asyncio.run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    # Esperou so o RESTANTE do cooldown duravel; depois 900 e latch na 3a.
    assert sleeps == [200, 900]
    assert len(refusal.state["refusals"]) == 3


def test_retomada_honra_latch_duravel():
    clock = FakeClock()
    refusal = SessionRefusalBudget()
    refusal.state.update(latched=True)
    conn = FakeConn([err("WrongResponse")], clock)
    sup, _ = make_sup([conn], clock, refusal_budget=refusal)
    with pytest.raises(StreamLatched) as exc:
        asyncio.run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert exc.value.reason == "session_refused_latch:restart"
    assert conn.sent == []  # nenhuma tentativa de conexao


def test_mercado_fechado_nao_consome_orcamento():
    # Recusa com mercado COMPROVADAMENTE fechado (hook trading_times): retry
    # fixo de 30 min SEM consumir a escada; sem hook, consome normal.
    clock = FakeClock()
    conns = [FakeConn([err("WrongResponse")], clock) for _ in range(3)]
    refusal = SessionRefusalBudget()
    sup, sleeps = make_sup(conns, clock, refusal_budget=refusal,
                           market_closed=lambda: True)
    with pytest.raises(Exception):
        asyncio.run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert sleeps == [1800, 1800, 1800]  # retry fixo, escada intacta
    assert refusal.state.get("refusals", []) == []
    assert type(refusal.state["market_closed_until"]) is int
    assert sup.stats["market_closed_retries"] == 3
    assert type(sup.stats["last_market_closed_at"]) is int


def test_mercado_fechado_veredito_estrito_true():
    # Veredito truthy que NAO e True exato (string) NAO desvia do orcamento:
    # consome a escada normalmente (anti-burla, revisao Driver).
    clock = FakeClock()
    conns = [FakeConn([err("WrongResponse")], clock)]
    refusal = SessionRefusalBudget()
    sup, sleeps = make_sup(conns, clock, refusal_budget=refusal,
                           market_closed=lambda: "fechado")
    with pytest.raises(Exception):
        asyncio.run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert sleeps == [300]  # escada normal, NAO o retry de mercado fechado
    assert len(refusal.state["refusals"]) == 1
    assert sup.stats.get("market_closed_retries", 0) == 0


def test_espera_mercado_fechado_duravel():
    # A espera de mercado fechado sobrevive a reinicio: instancia NOVA com o
    # mesmo estado honra o restante via status(); persistida idem.
    b = SessionRefusalBudget()
    assert b.record_market_closed(NOW) == 1800
    assert b.status(NOW + 100) == ('wait', 1700)
    b2 = SessionRefusalBudget(state=b.state)  # "reinicio"
    assert b2.status(NOW + 100) == ('wait', 1700)
    assert len(b.state.get("refusals", [])) == 0  # escada intacta


def test_schema_invalido_vira_latch_permanente():
    # Estado persistido invalido NAO pode responder ok: latch permanente
    # (latch_until None), qualquer que seja o desvio de schema.
    for bad in ({"cooldown_until": "bad"},
                {"latched": "true"},
                {"refusals": [-5]},
                {"refusals": [2, 1]},            # fora de ordem
                {"refusals": [True]},            # bool nao e int
                {"refusals": "1700000000"},
                {"latch_until": -1},
                {"chave_estranha": 1}):
        b = SessionRefusalBudget(state=dict(bad))
        assert b.status(NOW) == ('latched', None), bad
        assert b.state["latched"] is True and b.state["latch_until"] is None
        assert b.record(NOW) == -1  # latch permanente nao reabre


def test_relogio_invertido_grava_latch_permanente(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "s.sqlite"), isolation_level=None)
    b = _PersistedRefusalBudget(conn)
    assert b.record(NOW) == 300
    assert b.record(NOW - 100) == -1  # relogio invertido
    row = conn.execute(
        "SELECT v FROM stream_state WHERE k='session_refusal_budget'"
    ).fetchone()
    assert json.loads(row[0])["latched"] is True  # persistido ANTES de voltar
    b2 = _PersistedRefusalBudget(conn)  # boot seguinte NAO volta a ok
    assert b2.status(NOW) == ('latched', None)


def test_sentinel_duravel_quando_save_falha(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "s.sqlite"), isolation_level=None)
    b = _PersistedRefusalBudget(conn)

    def boom():
        raise sqlite3.OperationalError("falha forçada")

    b._save = boom
    assert b.record(NOW) == -1
    # Sentinel duravel em ARQUIVO SEPARADO gravado (nao depende do DB).
    arq = str(tmp_path / "s.sqlite") + ".session_refusal_latch"
    with open(arq) as f:
        assert f.read() == "latched\n"
    b2 = _PersistedRefusalBudget(conn)  # boot seguinte honra o sentinel
    assert b2.status(NOW) == ('latched', None)
    assert b2.record(NOW) == -1


def test_estado_corrompido_persistido_latcha(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "s.sqlite"), isolation_level=None)
    conn.execute("CREATE TABLE IF NOT EXISTS stream_state(k TEXT PRIMARY KEY, v TEXT)")
    conn.execute("INSERT INTO stream_state(k, v) VALUES('session_refusal_budget', '{json quebrado')")
    b = _PersistedRefusalBudget(conn)
    assert b.status(NOW) == ('latched', None)
    assert b.record(NOW) == -1  # corrompido = latch, nunca retry
    # Latch consolidado de forma duravel (arquivo separado).
    arq = str(tmp_path / "s.sqlite") + ".session_refusal_latch"
    with open(arq) as f:
        assert f.read() == "latched\n"


def test_falha_ao_persistir_recusa_latcha(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "s.sqlite"), isolation_level=None)
    b = _PersistedRefusalBudget(conn)
    conn.execute("DROP TABLE stream_state")  # _save vai falhar
    assert b.record(NOW) == -1  # sem durabilidade confiavel: latch
    assert b.state["latched"] is True
    assert b.state["latch_until"] is None  # permanente


def test_escada_persistida_sobrevive_reinicio(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "s.sqlite"), isolation_level=None)
    b1 = _PersistedRefusalBudget(conn)
    assert b1.record(NOW) == 300
    b2 = _PersistedRefusalBudget(conn)  # "reinicio" do processo
    assert b2.record(NOW + 301) == 900  # segue a escada, NAO zera
    b3 = _PersistedRefusalBudget(conn)
    assert b3.record(NOW + 1202) == -1  # 3a recusa trava, persiste entre subidas
    b4 = _PersistedRefusalBudget(conn)
    assert b4.status(NOW + 3603) == ('latched', None)


def test_stack_repassa_hook_mercado_fechado(tmp_path):
    # PublicStreamStack aceita market_closed e REPASSA ao supervisor
    # (revisao Driver: antes o hook morria no stack).
    from engine.data.stream.wiring import PublicStreamStack

    conn = sqlite3.connect(str(tmp_path / "s.sqlite"), isolation_level=None)
    hook = lambda: False  # noqa: E731

    async def factory():
        raise RuntimeError("sem transporte neste teste")

    stack = PublicStreamStack(conn, ["R_100"], transport_factory=factory,
                              market_closed=hook)
    assert stack.supervisor._market_closed is hook
    stack2 = PublicStreamStack(conn, ["R_100"], transport_factory=factory)
    assert stack2.supervisor._market_closed is None  # default OFF


def test_boot_latch_temporario_nao_consolida(tmp_path):
    # Latch TEMPORARIO valido (teto 3/24h com latch_until) NAO pode virar
    # sentinel permanente no boot (achado Driver sobre 03fe80a).
    conn = sqlite3.connect(str(tmp_path / "s.sqlite"), isolation_level=None)
    b1 = _PersistedRefusalBudget(conn)
    assert b1.record(NOW) == 300
    assert b1.record(NOW + 301) == 900
    assert b1.record(NOW + 1202) == -1  # 3a recusa: latch TEMPORARIO
    arq = str(tmp_path / "s.sqlite") + ".session_refusal_latch"
    b2 = _PersistedRefusalBudget(conn)  # boot com latch temporario valido
    assert not os.path.exists(arq)  # NENHUM sentinel permanente criado
    assert b2.status(NOW + 1300) == ('latched', None)
    # Janela deslizou: reabre sozinho, provando que o latch ficou temporario.
    assert b2.status(NOW + 86400 + 1203) == ('ok', 0)
    assert b2.record(NOW + 86400 + 1203) == 300


def test_load_distingue_ausencia_de_json_invalido(tmp_path):
    # Ausencia de registro = registro COMPLETO fresco; JSON null, lista ou
    # objeto parcial = latch permanente CONTROLADO (achado Driver).
    path = str(tmp_path / "a.sqlite")
    conn = sqlite3.connect(path, isolation_level=None)
    b = _PersistedRefusalBudget(conn)
    assert b.status(NOW) == ('ok', 0)  # ausente: fresco, nao latched
    assert set(b.state) == b._STATE_KEYS  # registro completo
    for payload in ("null", "[]", "{}", '{"refusals": []}'):
        conn.execute(
            "INSERT OR REPLACE INTO stream_state(k, v)"
            " VALUES('session_refusal_budget', ?)", (payload,))
        b = _PersistedRefusalBudget(conn)
        assert b.status(NOW) == ('latched', None), payload
        assert b.state["latch_until"] is None  # permanente
        conn.execute(
            "DELETE FROM stream_state WHERE k='session_refusal_latch'")
        arq = path + ".session_refusal_latch"
        if os.path.exists(arq):
            os.remove(arq)


def test_fallback_quando_arquivo_e_db_falham(tmp_path):
    # AMBOS os caminhos de durabilidade falham (arquivo impossivel + tabela
    # derrubada): record devolve -1, latch permanente em memoria, SEM
    # excecao — o processo atual nunca retenta (limite documentado).
    conn = sqlite3.connect(str(tmp_path / "s.sqlite"), isolation_level=None)
    b = _PersistedRefusalBudget(
        conn, latch_file=str(tmp_path / "dir-inexistente" / "x.latch"))
    conn.execute("DROP TABLE stream_state")
    assert b.record(NOW) == -1
    assert b.state["latched"] is True and b.state["latch_until"] is None
    assert b.status(NOW) == ('latched', None)


def test_relogio_invertido_contra_last_seen_duravel(tmp_path):
    # Relogio invertido compara com a ULTIMA OBSERVACAO duravel (last_seen),
    # nao so com a ultima recusa — inclusive apos espera de mercado fechado.
    conn = sqlite3.connect(str(tmp_path / "s.sqlite"), isolation_level=None)
    b = _PersistedRefusalBudget(conn)
    assert b.record_market_closed(NOW + 500) == 1800  # last_seen = NOW+500
    b2 = _PersistedRefusalBudget(conn)  # boot
    assert b2.record(NOW + 400) == -1  # NOW+400 < last_seen: invertido
    assert b2.state["latch_until"] is None  # permanente
    b3 = _PersistedRefusalBudget(conn)  # boot seguinte NAO volta a ok
    assert b3.status(NOW + 600) == ('latched', None)


def test_sentinel_presenca_trava_mesmo_corrompido(tmp_path):
    # Achado Driver sobre bdafb0d (fail-open): arquivo sentinel EXISTINDO com
    # conteudo corrompido, binario ou ilegivel TRAVA; nunca cai no DB como
    # prova de ausencia. DB limpo (sem rows) em todos os cenarios.
    arq = str(tmp_path / "s.sqlite.session_refusal_latch")
    cenarios = []
    with open(arq, "w") as f:
        f.write("lixo corrompido, nao e o conteudo esperado")
    cenarios.append("corrompido")
    for i, nome in enumerate(("corrompido", "binario", "ilegivel")):
        if nome == "binario":
            with open(arq, "wb") as f:
                f.write(b"\x00\xff\xfe\x80latched?")
        elif nome == "ilegivel":
            with open(arq, "w") as f:
                f.write("latched\n")
            os.chmod(arq, 0o000)
        conn = sqlite3.connect(str(tmp_path / "s.sqlite"),
                               isolation_level=None)
        b = _PersistedRefusalBudget(conn)
        assert b.status(NOW) == ('latched', None), nome
        conn.close()
        if nome == "ilegivel":
            os.chmod(arq, 0o600)
    os.remove(arq)
    # Sem arquivo e sem row: unico cenario que NAO trava.
    conn = sqlite3.connect(str(tmp_path / "s.sqlite"), isolation_level=None)
    assert _PersistedRefusalBudget(conn).status(NOW) == ('ok', 0)
