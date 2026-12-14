"""w3 (issue #307, decisão registrada): anti-flake do collector.

O teste antigo (test_w3_integration_collector.py) segue BYTE-IDENTICO.
Aqui o cenario determinista:

- o mock publica EOF depois dos 3 ticks: o consumidor do TickRecorder
  flusha o lote restante ANTES de sinalizar reconnect (sem depender do
  cancel no shutdown);
- o teste faz POLL do count no SQLite com deadline em vez do sleep
  fixo de 0.5s real (sob carga o ciclo nao cabia em 0.5s: count=0);
- excecao do collector_work NAO e engolida: qualquer raise reprova.

Sem skip, sem xfail, sem timeout global maior.
"""
from __future__ import annotations

import sqlite3
import threading
import time

from engine.collector_work import collector_work
from tests.test_w3_integration_collector import (
    MockPublicDerivClient,
    make_test_recorder_factory,
)

DEADLINE_S = 15.0
POLL_S = 0.05


def test_collector_eof_forca_flush_poll_com_deadline(tmp_path, monkeypatch):
    db_path = str(tmp_path / "coletor.db")
    monkeypatch.setenv("DERIV_API_TOKEN", "")
    monkeypatch.setenv(
        "DERIV_WS_URL",
        "wss://api.derivws.com/trading/v1/options/ws/public")
    monkeypatch.setenv("DERIV_SYMBOLS", "R_100")
    monkeypatch.setenv("DATABASE_PATH", db_path)
    monkeypatch.setenv("ODT_HOME", str(tmp_path))
    from engine.config import get_settings
    get_settings.cache_clear()

    mock_deriv = MockPublicDerivClient(log=None, ticks_to_send=3)
    factory = make_test_recorder_factory(db_path, mock_deriv)
    stop_event = threading.Event()
    falha: list[BaseException] = []

    def _run():
        try:
            collector_work(stop_event, factory=factory)
        except BaseException as exc:  # NAO engolir: qualquer raise reprova
            falha.append(exc)

    t = threading.Thread(target=_run, daemon=True)
    t.start()

    # Poll do count com deadline (nada de sleep fixo de 0.5s).
    deadline = time.monotonic() + DEADLINE_S
    count = 0
    while time.monotonic() < deadline:
        try:
            with sqlite3.connect(db_path) as conn:
                count = conn.execute(
                    "SELECT COUNT(*) FROM ticks").fetchone()[0]
        except sqlite3.Error:
            count = 0  # tabela ainda nao criada
        if count >= 3 or falha:
            break
        time.sleep(POLL_S)
    stop_event.set()
    t.join(timeout=30)

    assert not falha, f"collector_work levantou: {falha[0]!r}"
    assert not t.is_alive(), "collector_work nao morreu apos o stop"
    assert count >= 3, (
        f"EOF nao forcou o flush deterministico dos 3 ticks: {count}")
