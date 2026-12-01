"""Coletor agendado das fontes aprovadas: offline, fetchers injetados,
fila local da ponte. Sem rede."""
import json
from pathlib import Path

import pytest

from engine.bridge.pc_cloud_bridge import BridgeReceiver, LocalQueue
from engine.ops.coletor_fontes import SOURCES, collect

FIX = Path(__file__).parent / "fixtures"
KEY = b"k" * 32
NOW = 1_794_088_800  # 2026-11-07 22:00 UTC: janela válida dos fixtures reais


def _fetchers():
    return {
        "vix": lambda: (FIX / "vixcls_fred_tail.csv").read_text(),
    }


def test_coleta_vix_para_fila_local(tmp_path):
    q = LocalQueue(tmp_path)
    out = collect(_fetchers(), q, KEY, now=NOW)
    assert out["failed"] == {} and out["accepted"] >= 1
    # envelopes assinados na fila passam pelo receiver da ponte
    rx = BridgeReceiver(KEY, tmp_path / "replay.db", now=lambda: NOW)
    for env in q.pending():
        assert rx.receive(env)["status"] == "accepted"
        assert env["command"] == "push_evidence"
        rec = env["payload"]["evidence"]
        assert rec["research_only"] is True and "digest" in rec
        assert rec["kind"] in ("macro", "metric")


def test_fonte_falhando_latcha_sem_derrubar_outras(tmp_path):
    fetchers = _fetchers()
    def quebrado():
        raise RuntimeError("segredo interno que não pode vazar")
    fetchers["vix"] = quebrado
    out = collect(fetchers, LocalQueue(tmp_path), KEY, now=NOW)
    assert out["failed"] == {"vix": "RuntimeError"}  # tipo, não mensagem
    assert out["accepted"] == 0  # unica fonte quebrada


def test_fetcher_ausente_registrado(tmp_path):
    out = collect({}, LocalQueue(tmp_path), KEY, now=NOW)
    assert out["failed"]["vix"] == "fetcher_ausente"
    assert out["accepted"] == 0


def test_replay_da_mesma_coleta_nao_duplica(tmp_path):
    q = LocalQueue(tmp_path)
    collect(_fetchers(), q, KEY, now=NOW)
    rx = BridgeReceiver(KEY, tmp_path / "replay.db", now=lambda: NOW)
    for env in q.pending():
        rx.receive(env)
    # reprocessar a MESMA fila (ex.: replay após crash) = duplicados, não efeitos
    for env in q.pending():
        assert rx.receive(env)["status"] == "duplicate"


def test_mapa_de_fontes_aprovado_pelo_dono():
    assert set(SOURCES) == {"vix"}


def test_reason_code_preservado_no_agregador(tmp_path):
    """Revisão do dev: cooldown_active aparecia só como classe FetchError.
    Reason code controlado passa; mensagem livre continua virando classe."""
    from engine.ops.http_fetchers import FetchError, make_fetcher
    calls = {"n": 0}

    def rede_falha(*a):
        calls["n"] += 1
        raise FetchError("fake_net_down")

    f = make_fetcher("https://example.invalid/", transport=rede_falha,
                     clock=lambda: 1000)
    q = LocalQueue(tmp_path)
    out = collect({"vix": f}, q, KEY, now=NOW)
    assert out["failed"]["vix"] == "fake_net_down"
    # segunda coleta: cooldown ativo -> motivo preservado, sem nova chamada
    out2 = collect({"vix": f}, q, KEY, now=NOW)
    assert out2["failed"]["vix"] == "cooldown_active"
    assert calls["n"] == 1

    def rede_livre(*a):
        raise FetchError("500 Internal Server Error <html>vazamento?</html>")

    out3 = collect({"vix": make_fetcher("https://example.invalid/",
                                               transport=rede_livre,
                                               clock=lambda: 2000)},
                   q, KEY, now=NOW)
    assert out3["failed"]["vix"] == "FetchError"  # texto livre: só a classe
