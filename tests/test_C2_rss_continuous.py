"""Frente C: runner contínuo de RSS (engine/jobs/rss_continuous.py).

Tudo local: HTTP falso injetado, relógio/monotônico falsos, sleep que avança
o relógio falso. Zero rede, zero Windows, zero modelos/ordens.
"""
import asyncio
import json
import sqlite3

import pytest

from engine.jobs.news_runtime import NewsRuntime
from engine.jobs.rss_continuous import ContinuousRssRunner

NOW = 1_800_000_000

FEED = (
    b'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>'
    b'<item><title>Fed keeps rates unchanged</title>'
    b'<link>https://example.com/noticia-1</link>'
    b'<pubDate>Wed, 04 Nov 2026 12:00:00 GMT</pubDate></item>'
    b'</channel></rss>'
)

FED_URL = "https://www.federalreserve.gov/feeds/press_all.xml"
ECB_URL = "https://www.ecb.europa.eu/rss/press.html"
# v22x36f (item 2): 5 novos bancos centrais aprovados passam a ser
# coletados junto; fixtures cobrem as 7 URLs para manter os cenarios.
NEW_CB_URLS = ("https://www.rba.gov.au/rss/rss-cb-media-releases.xml",
               "https://www.bankofcanada.ca/content_type/press-releases/feed/",
               "https://www.snb.ch/public/rss/en/news",
               "https://www.boj.or.jp/en/rss/whatsnew.xml",
               "https://www.rbnz.govt.nz/feeds/news")
ALL_URLS = (FED_URL, ECB_URL) + NEW_CB_URLS
ALL_IDS = {"federal_reserve", "ecb", "rba_media", "boc_press",
           "snb_news", "boj_whatsnew", "rbnz_news"}


def ok_routes(**overrides):
    routes = {u: FakeResponse() for u in ALL_URLS}
    routes.update(overrides)
    return routes


class FakeResponse:
    def __init__(self, status=200, chunks=(FEED,)):
        self.status_code = status
        self._chunks = list(chunks)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def aiter_bytes(self):
        async def gen():
            for chunk in self._chunks:
                yield chunk
        return gen()


class FakeClient:
    """routes: url -> FakeResponse | callable(url)->FakeResponse | Exception."""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    def stream(self, method, url, headers=None):
        self.requests.append(url)
        route = self.routes.get(url)
        if callable(route):
            route = route(url)
        if route is None:
            return FakeResponse(404)
        if isinstance(route, Exception):
            raise route
        return route


class FakeClock:
    def __init__(self, start=NOW):
        self.t = float(start)

    def time(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def make_sleep(clock, delays=None):
    async def fake_sleep(seconds):
        if delays is not None:
            delays.append(seconds)
        clock.advance(seconds)
    return fake_sleep


def make_runner(tmp_path, clock, **kwargs):
    # Medidor de RSS injetado por padrão: sem isso o guard lê o pico real do
    # processo de teste e a suíte completa pode derrubá-lo (achado do dev A).
    kwargs.setdefault("rss_kb", lambda: 0)
    return ContinuousRssRunner(
        tmp_path / "rss.db", tmp_path / "status.json", tmp_path / "runner.json",
        clock=clock.time, monotonic=clock.time, **kwargs)


def run(coro):
    return asyncio.run(coro)


# --- rodadas reais com NewsRuntime -----------------------------------------

def test_duas_rodadas_reais_e_relatorio(tmp_path):
    clock = FakeClock()
    delays = []
    client = FakeClient(ok_routes())
    runner = make_runner(tmp_path, clock)
    report = run(runner.run(client, sleep=make_sleep(clock, delays),
                            max_rounds=2))
    assert report["schema"] == "omnidayt.rss_continuous.v1"
    assert report["rounds"] == 2
    assert report["stop_reason"] == "max_rounds_reached"
    assert report["latched"] is False
    assert report["active"] is False
    assert report["orders"] is False and report["model_calls"] is False
    assert report["trades"] is False
    assert report["continuity_is_not_trading_evidence"] is True
    # as 7 fontes coletaram de verdade (no cliente falso)
    conn = sqlite3.connect(str(tmp_path / "rss.db"))
    assert conn.execute("SELECT COUNT(*) FROM source_items").fetchone()[0] == 7
    rounds = conn.execute(
        "SELECT stop_reason, finished_at, sources_ok FROM runner_rounds").fetchall()
    conn.close()
    assert len(rounds) == 2
    assert all(r[0] == "two_hour_checkpoint" and r[1] is not None for r in rounds)
    # deduplicação: mesmas notícias em rodadas novas não duplicam linhas
    assert set(report["sources"]) == ALL_IDS
    for info in report["sources"].values():
        assert info["status"] == "ok"
        assert info["last_success_age_s"] is not None


def test_dedup_entre_rodadas(tmp_path):
    clock = FakeClock()
    client = FakeClient(ok_routes())
    runner = make_runner(tmp_path, clock)
    run(runner.run(client, sleep=make_sleep(clock), max_rounds=2))
    conn = sqlite3.connect(str(tmp_path / "rss.db"))
    # 1 item por fonte apesar de várias passadas: PK (source, link)
    assert conn.execute("SELECT COUNT(*) FROM source_items").fetchone()[0] == 7
    conn.close()


# --- parada controlada ------------------------------------------------------

def test_stop_file_entre_rodadas(tmp_path):
    clock = FakeClock()
    stop = tmp_path / "PARE"
    client = FakeClient(ok_routes())
    runner = make_runner(tmp_path, clock, stop_file=stop)

    async def sleep_e_para(seconds):
        clock.advance(seconds)
        if clock.t >= NOW + 7200 and not stop.exists():
            stop.write_text("sair")

    report = run(runner.run(client, sleep=sleep_e_para))
    assert report["stop_reason"] == "stop_requested"
    assert report["active"] is False
    assert report["rounds"] == 1


def test_stop_file_durante_rodada_para_rapido(tmp_path):
    """should_stop chega ao NewsRuntime: para entre fontes, não espera 2h."""
    clock = FakeClock()
    stop = tmp_path / "PARE"

    def fed_route(url):
        stop.write_text("sair")  # pedido de parada chega após a 1ª fonte
        return FakeResponse()

    client = FakeClient(ok_routes(**{FED_URL: fed_route}))
    runner = make_runner(tmp_path, clock, stop_file=stop)
    report = run(runner.run(client, sleep=make_sleep(clock)))
    assert report["stop_reason"] == "stop_requested"
    # demais fontes nunca buscadas: parada honrada no meio da rodada
    assert client.requests == [FED_URL]
    assert report["last_round_stop_reason"] == "stop_requested"


def test_news_runtime_sem_should_stop_compativel(tmp_path):
    """Comportamento antigo preservado: should_stop=None (padrão) não altera nada."""
    clock = FakeClock()
    client = FakeClient(ok_routes())
    runtime = NewsRuntime(tmp_path / "rss.db", tmp_path / "status.json",
                          clock=clock.time, monotonic=clock.time,
                          rss_kb=lambda: 0)
    run(runtime.run(client, sleep=make_sleep(clock)))
    assert runtime.stop_reason == "two_hour_checkpoint"
    assert all(s["status"] == "ok" for s in runtime.state.values())


# --- falhas: backoff e latch -------------------------------------------------

def _failing_factory(exc_factory, fail_times=None, terminal_reason=None):
    calls = {"n": 0}

    class FakeRuntime:
        def __init__(self, *args, **kwargs):
            self.state = {}
            self.stop_reason = None

        async def run(self, client, *, sleep, context_output=None):
            calls["n"] += 1
            if fail_times is None or calls["n"] <= fail_times:
                raise exc_factory()
            self.stop_reason = terminal_reason or "two_hour_checkpoint"

    FakeRuntime.calls = calls
    return FakeRuntime


def test_erro_uma_vez_depois_recupera(tmp_path):
    clock = FakeClock()
    delays = []
    factory = _failing_factory(lambda: RuntimeError("rede caiu"), fail_times=1)
    runner = make_runner(tmp_path, clock, runtime_factory=factory)
    report = run(runner.run(FakeClient({}), sleep=make_sleep(clock, delays),
                            max_rounds=1))
    assert report["rounds"] == 1
    assert report["consecutive_errors"] == 0
    assert report["latched"] is False
    assert delays == [60.0]  # backoff base após a 1ª falha


def test_erros_consecutivos_ate_o_teto(tmp_path):
    clock = FakeClock()
    delays = []
    factory = _failing_factory(lambda: RuntimeError("sempre falha"))
    runner = make_runner(tmp_path, clock, runtime_factory=factory,
                         max_consecutive_errors=3)
    report = run(runner.run(FakeClient({}), sleep=make_sleep(clock, delays)))
    assert report["stop_reason"] == "consecutive_error_cap"
    assert report["latched"] is True
    assert report["active"] is False
    assert report["last_error_class"] == "RuntimeError"
    assert delays == [60.0, 120.0]  # backoff crescente, sem loop apertado
    conn = sqlite3.connect(str(tmp_path / "rss.db"))
    rounds = conn.execute(
        "SELECT stop_reason FROM runner_rounds ORDER BY id").fetchall()
    conn.close()
    assert [r[0] for r in rounds] == ["error_RuntimeError"] * 3


def test_motivo_terminal_nao_tenta_de_novo(tmp_path):
    clock = FakeClock()
    factory = _failing_factory(lambda: AssertionError("não devia chamar"),
                               fail_times=0, terminal_reason="row_limit")
    runner = make_runner(tmp_path, clock, runtime_factory=factory)
    report = run(runner.run(FakeClient({}), sleep=make_sleep(clock)))
    assert report["stop_reason"] == "row_limit"
    assert report["latched"] is True
    assert factory.calls["n"] == 1  # sem retry em motivo terminal


def test_crash_deixa_linha_de_rodada_aberta(tmp_path):
    """Kill/crash real não pode ser simulado; BaseException prova o caminho:
    a linha da rodada fica com finished_at NULL — evidência de interrupção,
    nunca reescrita como sucesso."""
    clock = FakeClock()
    factory = _failing_factory(lambda: KeyboardInterrupt())
    runner = make_runner(tmp_path, clock, runtime_factory=factory)
    with pytest.raises(KeyboardInterrupt):
        run(runner.run(FakeClient({}), sleep=make_sleep(clock)))
    conn = sqlite3.connect(str(tmp_path / "rss.db"))
    row = conn.execute(
        "SELECT started_at, finished_at, stop_reason FROM runner_rounds").fetchone()
    conn.close()
    assert row[0] is not None and row[1] is None and row[2] is None


# --- integração com a recuperação -------------------------------------------

def test_recovery_nao_pronta_impede_arranque(tmp_path):
    """Status fresco com active=true: o runner não compete com outro processo."""
    clock = FakeClock()
    status = tmp_path / "status.json"
    from datetime import datetime, timezone
    status.write_text(json.dumps({
        "active": True, "stop_reason": None,
        "checked_at": datetime.fromtimestamp(NOW - 10, timezone.utc).isoformat(),
        "sources": {"ecb": {"status": "ok", "last_success": NOW - 10}},
    }))
    factory = _failing_factory(lambda: AssertionError("não devia rodar"))
    runner = make_runner(tmp_path, clock, runtime_factory=factory)
    report = run(runner.run(FakeClient({}), sleep=make_sleep(clock)))
    assert report["stop_reason"] == "recovery_not_ready"
    assert report["latched"] is True
    assert factory.calls["n"] == 0
    assert report["last_recovery"]["previous_status"] == "possibly_running"


def test_crash_anterior_recuperado_e_rodada_segue(tmp_path):
    """Status de crash (active velho) é marcado e a coleta recomeça."""
    clock = FakeClock()
    status = tmp_path / "status.json"
    from datetime import datetime, timezone
    status.write_text(json.dumps({
        "active": True, "stop_reason": None,
        "checked_at": datetime.fromtimestamp(NOW - 7200, timezone.utc).isoformat(),
        "sources": {"ecb": {"status": "latched_deadline", "last_success": None}},
    }))
    client = FakeClient(ok_routes())
    runner = make_runner(tmp_path, clock)
    report = run(runner.run(client, sleep=make_sleep(clock), max_rounds=1))
    assert report["rounds"] == 1
    assert report["last_recovery"]["previous_status"] == "interrupted"
    assert report["last_recovery"]["unlatched"] == {"ecb": "retry_pending"}
    assert report["sources"]["ecb"]["status"] == "ok"


def test_validacoes_do_runner(tmp_path):
    clock = FakeClock()
    with pytest.raises(ValueError):
        make_runner(tmp_path, clock, max_consecutive_errors=0)
    with pytest.raises(ValueError):
        make_runner(tmp_path, clock, backoff_base_s=0)
    runner = make_runner(tmp_path, clock)
    with pytest.raises(ValueError):
        run(runner.run(FakeClient({}), max_rounds=0))
    with pytest.raises(ValueError):
        ContinuousRssRunner(tmp_path / "sem-dir" / "rss.db",
                            tmp_path / "status.json", tmp_path / "runner.json",
                            clock=clock.time, monotonic=clock.time)


def test_relatorio_escrito_atomicamente(tmp_path):
    clock = FakeClock()
    client = FakeClient(ok_routes())
    runner = make_runner(tmp_path, clock)
    run(runner.run(client, sleep=make_sleep(clock), max_rounds=1))
    payload = json.loads((tmp_path / "runner.json").read_text())
    assert payload["schema"] == "omnidayt.rss_continuous.v1"
    assert payload["sources_scope"] == "approved_registry_sources_only"
    assert not (tmp_path / "runner.tmp").exists()  # tmp sempre substituído


# --- robustez adicional (marco 2) -------------------------------------------

def test_recovery_que_falha_entra_no_backoff(tmp_path):
    """Exceção dentro da recuperação não mata o runner: vira erro com backoff."""
    clock = FakeClock()
    delays = []
    chamadas = {"n": 0}

    def recovery_ruim(**kwargs):
        chamadas["n"] += 1
        if chamadas["n"] == 1:
            raise OSError("disco ocupado")
        return {"ready": True, "previous_status": "no_previous_status",
                "unlatched": {}, "retention": None}

    factory = _failing_factory(lambda: AssertionError("x"), fail_times=0)
    runner = make_runner(tmp_path, clock, runtime_factory=factory,
                         recovery=recovery_ruim)
    report = run(runner.run(FakeClient({}), sleep=make_sleep(clock, delays),
                            max_rounds=1))
    assert report["rounds"] == 1
    assert report["consecutive_errors"] == 0
    assert delays == [60.0]


def test_recovery_sempre_ruim_latcha(tmp_path):
    clock = FakeClock()
    delays = []

    def recovery_ruim(**kwargs):
        raise OSError("persistente")

    runner = make_runner(tmp_path, clock, recovery=recovery_ruim,
                         max_consecutive_errors=2)
    report = run(runner.run(FakeClient({}), sleep=make_sleep(clock, delays)))
    assert report["stop_reason"] == "consecutive_error_cap"
    assert report["latched"] is True
    assert report["last_error_class"] == "OSError"
    assert delays == [60.0]


def test_parse_args_cli():
    from engine.jobs.rss_continuous import _parse_args
    args = _parse_args(["--db", "a.db", "--status", "s.json", "--report",
                        "r.json", "--max-rounds", "3", "--batch-two"])
    assert args.db == "a.db" and args.max_rounds == 3 and args.batch_two
    assert args.stop_file is None and not args.geopolitics
    with pytest.raises(SystemExit):
        _parse_args(["--status", "s.json"])  # faltam --db e --report


def test_importar_modulo_nao_puxa_httpx():
    import subprocess
    import sys
    out = subprocess.run(
        [sys.executable, "-c",
         "import sys; import engine.jobs.rss_continuous; "
         "sys.exit(1 if 'httpx' in sys.modules else 0)"],
        capture_output=True)
    assert out.returncode == 0, out.stderr.decode()


def test_batch_two_e_gdelt_passam_pelo_runner(tmp_path):
    """Flags do runner chegam ao NewsRuntime: 7 aprovadas + 2 Agência Brasil + GDELT."""
    from engine.jobs.news_runtime import BATCH_TWO, GDELT
    clock = FakeClock()
    urls = list(ALL_URLS)
    urls += [s.url for s in BATCH_TWO] + [GDELT.url]
    client = FakeClient({u: FakeResponse() for u in urls})
    runner = make_runner(tmp_path, clock, include_batch_two=True,
                         include_geopolitics=True)
    report = run(runner.run(client, sleep=make_sleep(clock), max_rounds=1))
    assert report["rounds"] == 1
    assert len(report["sources"]) == 10
    assert set(report["sources"]) == ALL_IDS | {"agencia_brasil_economia",
                                                "agencia_brasil_internacional",
                                                "gdelt_geopolitics"}
    conn = sqlite3.connect(str(tmp_path / "rss.db"))
    assert conn.execute("SELECT COUNT(*) FROM source_items").fetchone()[0] == 10
    conn.close()


def test_fonte_404_latcha_e_runner_para(tmp_path):
    """Fonte com 404 latcha; se TODAS latcham, o motivo terminal encerra o runner."""
    clock = FakeClock()
    client = FakeClient({u: FakeResponse(404) for u in ALL_URLS})
    runner = make_runner(tmp_path, clock)
    report = run(runner.run(client, sleep=make_sleep(clock)))
    assert report["last_round_stop_reason"] == "all_sources_latched"
    assert report["latched"] is True
    assert report["stop_reason"] == "all_sources_latched"
    assert report["sources"]["federal_reserve"]["status"] == "latched_http_404"


def test_falha_transitoria_destravada_na_rodada_seguinte(tmp_path):
    """Timeout latcha na rodada 1; recovery destrava; rodada 2 coleta."""
    clock = FakeClock()
    estado = {"falhar": True}

    def fed_route(url):
        if estado["falhar"]:
            raise TimeoutError("timeout simulado")
        return FakeResponse()

    client = FakeClient(ok_routes(**{FED_URL: fed_route}))
    runner = make_runner(tmp_path, clock)

    original_sleep = make_sleep(clock)

    async def sleep_e_volta(seconds):
        await original_sleep(seconds)
        estado["falhar"] = False  # rede "volta" depois da 1ª rodada

    report = run(runner.run(client, sleep=sleep_e_volta, max_rounds=2))
    assert report["rounds"] == 2
    assert report["last_recovery"]["unlatched"].get("federal_reserve") == "retry_pending"
    assert report["sources"]["federal_reserve"]["status"] == "ok"
    assert report["sources"]["ecb"]["status"] == "ok"


def test_news_runtime_preserva_unlatch_count(tmp_path):
    """O contador do rss_recovery sobrevive à reescrita do status pelo runtime.

    Sem isso, espelho SQLite > JSON viraria o caso normal pós-retry e a
    recuperação reemitiria destraves de graça (retry infinito).
    """
    status = tmp_path / "status.json"
    status.write_text(json.dumps({
        "active": False, "stop_reason": None, "checked_at": "2027-01-14T22:40:00+00:00",
        "sources": {
            "federal_reserve": {"status": "recovered_retry_pending", "requests": 5,
                                "items": 0, "last_success": None, "unlatch_count": 2},
            "ecb": {"status": "latched_http_404", "requests": 1, "items": 0,
                    "last_success": None, "unlatch_count": 1},
        }}))
    clock = FakeClock()
    runtime = NewsRuntime(tmp_path / "rss.db", status,
                          clock=clock.time, monotonic=clock.time)
    assert runtime.state["federal_reserve"]["unlatch_count"] == 2
    assert runtime.state["federal_reserve"]["status"] == "not_started"
    # latch terminal: entrada preservada inteira, contador junto
    assert runtime.state["ecb"]["status"] == "latched_http_404"
    assert runtime.state["ecb"]["unlatch_count"] == 1
    # relatório regravado mantém o contador (contrato com o recovery)
    report = runtime.report()
    assert report["sources"]["federal_reserve"]["unlatch_count"] == 2


def test_news_runtime_ignora_unlatch_count_invalido(tmp_path):
    status = tmp_path / "status.json"
    status.write_text(json.dumps({
        "active": False, "stop_reason": None, "checked_at": "2027-01-14T22:40:00+00:00",
        "sources": {
            "federal_reserve": {"status": "ok", "requests": 5, "items": 0,
                                "last_success": None, "unlatch_count": "muitos"},
            "ecb": {"status": "ok", "requests": 1, "items": 0,
                    "last_success": None, "unlatch_count": -3},
        }}))
    clock = FakeClock()
    runtime = NewsRuntime(tmp_path / "rss.db", status,
                          clock=clock.time, monotonic=clock.time)
    assert "unlatch_count" not in runtime.state["federal_reserve"]
    assert "unlatch_count" not in runtime.state["ecb"]


# --- rss_limit terminal + medidor injetável (achado do dev A) ---------------

def test_rss_limit_e_terminal_no_runner(tmp_path):
    """rss_limit é marca d'água alta do processo: reabrir rodada seria loop
    apertado garantido. O runner DEVE latchar na primeira ocorrência."""
    clock = FakeClock()
    factory = _failing_factory(lambda: AssertionError("não devia chamar"),
                               fail_times=0, terminal_reason="rss_limit")
    runner = make_runner(tmp_path, clock, runtime_factory=factory)
    report = run(runner.run(FakeClient({}), sleep=make_sleep(clock)))
    assert report["stop_reason"] == "rss_limit"
    assert report["latched"] is True
    assert factory.calls["n"] == 1  # sem loop de reinício


def test_news_runtime_rss_acima_do_teto_para_rodada(tmp_path):
    clock = FakeClock()
    client = FakeClient(ok_routes())
    runtime = NewsRuntime(tmp_path / "rss.db", tmp_path / "status.json",
                          clock=clock.time, monotonic=clock.time,
                          rss_kb=lambda: 200 * 1024)
    run(runtime.run(client, sleep=make_sleep(clock)))
    assert runtime.stop_reason == "rss_limit"
    assert client.requests == []  # guard dispara antes de qualquer fetch


# --- poda do ledger runner_rounds (achado do dev A) -------------------------

LEDGER_DDL = ("CREATE TABLE runner_rounds("
              "id INTEGER PRIMARY KEY AUTOINCREMENT, started_at INTEGER NOT NULL,"
              "finished_at INTEGER, stop_reason TEXT, sources_ok INTEGER,"
              "sources_latched INTEGER, items_total INTEGER)")


def _seed_ledger(db, rows):
    conn = sqlite3.connect(str(db))
    conn.execute(LEDGER_DDL)
    conn.executemany(
        "INSERT INTO runner_rounds(started_at, finished_at, stop_reason)"
        " VALUES(?,?,?)", rows)
    conn.commit()
    conn.close()


def test_poda_ledger_apaga_so_rodadas_encerradas_velhas(tmp_path):
    clock = FakeClock()
    runner = make_runner(tmp_path, clock)
    db = tmp_path / "rss.db"
    velho = NOW - 40 * 86400
    _seed_ledger(db, [(velho, velho + 10, "two_hour_checkpoint"),
                      (velho, None, None),          # prova de crash: nunca podada
                      (NOW - 60, NOW - 50, "stop_requested")])
    conn = sqlite3.connect(str(db))
    runner._ledger_prune(conn, NOW)
    rows = conn.execute(
        "SELECT started_at, finished_at FROM runner_rounds ORDER BY id").fetchall()
    conn.close()
    assert (velho, None) in rows            # crash preservado
    assert (velho, velho + 10) not in rows  # encerrada velha podada
    assert (NOW - 60, NOW - 50) in rows     # encerrada recente fica


def test_poda_ledger_por_quantidade_mantem_as_mais_novas(tmp_path):
    clock = FakeClock()
    runner = make_runner(tmp_path, clock, ledger_max_rows=100,
                         ledger_max_age_s=90 * 86400)
    db = tmp_path / "rss.db"
    _seed_ledger(db, [(NOW - 1000 + i, NOW - 999 + i, "two_hour_checkpoint")
                      for i in range(150)] + [(NOW, None, None)])
    conn = sqlite3.connect(str(db))
    runner._ledger_prune(conn, NOW)
    rows = conn.execute(
        "SELECT COUNT(*), MIN(started_at), MAX(finished_at) FROM runner_rounds"
        " WHERE finished_at IS NOT NULL").fetchone()
    aberta = conn.execute(
        "SELECT COUNT(*) FROM runner_rounds WHERE finished_at IS NULL").fetchone()[0]
    conn.close()
    assert rows[0] == 100               # teto de encerradas
    assert rows[1] == NOW - 1000 + 50   # as 50 mais antigas saíram
    assert aberta == 1                  # prova de crash intacta


def test_poda_ledger_valida_parametros(tmp_path):
    clock = FakeClock()
    with pytest.raises(ValueError):
        make_runner(tmp_path, clock, ledger_max_age_s=3600)
    with pytest.raises(ValueError):
        make_runner(tmp_path, clock, ledger_max_rows=10)
    with pytest.raises(ValueError):
        make_runner(tmp_path, clock, ledger_max_rows=100.5)
