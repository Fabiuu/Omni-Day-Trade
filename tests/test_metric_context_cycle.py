"""Ciclo de contexto de métricas: offline, fila local, artefato atômico."""
import json
import pytest
from engine.bridge.pc_cloud_bridge import BridgeReceiver, LocalQueue
from engine.jobs.metric_context_cycle import drain_metric_context
from engine.ops.coletor_fontes import collect

FIX = __import__("pathlib").Path(__file__).parent / "fixtures"
KEY = b"k" * 32
import time
NOW = 1_794_088_800  # 2026-11-07 22:00 UTC: janela válida dos fixtures reais


def _fetchers():
    return {
        "vix": lambda: (FIX / "vixcls_fred_tail.csv").read_text(),
    }


def test_drain_gera_bundle_e_limpa_fila(tmp_path):
    q = LocalQueue(tmp_path)
    collect(_fetchers(), q, KEY, now=NOW)
    rx = BridgeReceiver(KEY, tmp_path / "replay.db", now=lambda: NOW)
    out = drain_metric_context(q, rx, symbol="VIX", asset_class="index",
                               output=tmp_path / "ctx.json", now=NOW)
    assert out["schema"] == "omnidayt.metric_context.v1"
    assert out["status"] == "prepared_not_consumed" and out["orders"] is False
    assert out["evidence"]["accepted"], "nenhum evidence aceito"
    assert out["queue_remaining"] == 0
    on_disk = json.loads((tmp_path / "ctx.json").read_text())
    assert on_disk["digest"] == out["digest"]


def test_segundo_ciclo_sem_novos_envelopes(tmp_path):
    q = LocalQueue(tmp_path)
    collect(_fetchers(), q, KEY, now=NOW)
    rx = BridgeReceiver(KEY, tmp_path / "replay.db", now=lambda: NOW)
    drain_metric_context(q, rx, symbol="VIX", asset_class="index",
                         output=tmp_path / "ctx.json", now=NOW)
    ctx = tmp_path / "ctx.json"
    antes = ctx.read_bytes()
    out2 = drain_metric_context(q, rx, symbol="VIX", asset_class="index",
                                output=ctx, now=NOW)
    # fila vazia + bundle existente: preserva o anterior (nunca sobrescreve
    # evidência boa com lista vazia)
    assert out2["preserved_existing"] is True
    assert out2["bridge"]["envelopes"] == 0
    assert ctx.read_bytes() == antes
    assert out2["evidence"]["accepted"]  # evidência continua intacta


def test_escopo_errado_fica_na_fila_para_dreno_certo(tmp_path):
    q = LocalQueue(tmp_path)
    collect(_fetchers(), q, KEY, now=NOW)  # so VIX
    rx = BridgeReceiver(KEY, tmp_path / "replay.db", now=lambda: NOW)
    out = drain_metric_context(q, rx, symbol="EURUSD", asset_class="forex",
                               output=tmp_path / "ctx.json", now=NOW)
    assert out["evidence"]["accepted"] == []
    assert any(r["reason"] == "wrong_symbol_scope"
               for r in out["bridge"]["rejected"])
    assert out["queue_remaining"] > 0  # escopo errado NÃO sai da fila
    # dreno do símbolo certo recupera tudo
    out_vix = drain_metric_context(q, rx, symbol="VIX", asset_class="index",
                                   output=tmp_path / "ctx3.json", now=NOW)
    assert out_vix["evidence"]["accepted"]
    assert out_vix["queue_remaining"] == 0


def test_envelope_adulterado_nao_entra(tmp_path):
    q = LocalQueue(tmp_path)
    collect(_fetchers(), q, KEY, now=NOW)
    env = q.pending()[0]
    env["payload"]["evidence"]["payload"]["value"] = 999999.0  # adulterado
    rx = BridgeReceiver(KEY, tmp_path / "replay.db", now=lambda: NOW)
    out = drain_metric_context(q, rx, symbol="VIX", asset_class="index",
                               output=tmp_path / "ctx.json", now=NOW)
    valores = [r["payload"]["value"] for r in out["evidence"]["accepted"]]
    assert 999999.0 not in valores
