"""Testes do relatorio acerto vs breakeven (item 24).

Cortes por payout/par/hora com intervalo de Wilson e tamanho de
amostra. Ops sinteticas deterministas para a conta; replay sobre a
fixture SINTETICA do item 4 (seed 42, nunca dado real) para o
pipeline; consistencia do relatorio real commitado em analysis/.
"""
import json
from pathlib import Path

import pytest

from analysis import acerto_breakeven as ab
from engine.storage.medidor_estatistica import breakeven as be_motor
from engine.storage.medidor_estatistica import wilson as wilson_motor

RELATORIO_REAL = (
    Path(__file__).resolve().parents[2]
    / "analysis" / "relatorio-acerto-breakeven-20261210.json"
)
FIXTURE = Path(__file__).parent / "fixtures" / "candles_frxEURUSD.json"


def _op(symbol="frxEURUSD", resultado="win", payout=1.75, hora=12):
    return {"symbol": symbol, "direction": "CALL", "epoch": 1780679700,
            "hora_brt": hora, "result": resultado, "pnl": 0.75,
            "payout": payout, "motivo": "teste"}


def _ops(n_win, n_loss, **kw):
    return [_op(resultado="win", **kw) for _ in range(n_win)] + [
        _op(resultado="loss", **kw) for _ in range(n_loss)]


def test_breakeven_por_payout():
    rel = ab.cortes(_ops(10, 10, payout=1.75))
    assert rel["total"]["breakeven"] == pytest.approx(be_motor(1.75))
    assert rel["total"]["breakeven"] == pytest.approx(1 / 1.75)
    rel = ab.cortes(_ops(10, 10, payout=1.95))
    assert rel["total"]["breakeven"] == pytest.approx(1 / 1.95)
    # payouts mistos viram baldes separados
    ops = _ops(5, 5, payout=1.75) + _ops(5, 5, payout=1.95)
    rel = ab.cortes(ops)
    assert sorted(rel["por_payout"]) == ["1.75", "1.95"]
    assert rel["por_payout"]["1.75"]["n"] == 10
    assert rel["por_payout"]["1.95"]["n"] == 10
    assert rel["por_payout"]["1.75"]["breakeven"] == pytest.approx(1 / 1.75)
    assert rel["por_payout"]["1.95"]["breakeven"] == pytest.approx(1 / 1.95)


def test_wilson_intervalo_contem_acerto():
    rel = ab.cortes(_ops(50, 50))
    total = rel["total"]
    lo, hi = wilson_motor(50, 100)
    assert total["ic_inf"] == pytest.approx(lo)
    assert total["ic_sup"] == pytest.approx(hi)
    assert total["ic_inf"] < total["acerto"] < total["ic_sup"]
    assert total["acerto"] == pytest.approx(0.5)


def test_sem_amostra():
    rel = ab.cortes([])
    total = rel["total"]
    assert total["n"] == 0
    assert total["acerto"] is None
    assert total["ic_inf"] is None and total["ic_sup"] is None
    assert total["acima_breakeven"] is None
    assert total["conclusao"] == "sem_amostra"
    assert total["breakeven"] is None
    # toda hora sem dado e balde sem_amostra
    assert len(rel["por_hora"]) == 24
    assert all(b["conclusao"] == "sem_amostra"
               for b in rel["por_hora"].values())


def test_conclusao_acima_abaixo_inconclusivo():
    assert ab.cortes(_ops(95, 5))["total"]["conclusao"] == "acima"
    assert ab.cortes(_ops(5, 95))["total"]["conclusao"] == "abaixo"
    assert ab.cortes(_ops(57, 43))["total"]["conclusao"] == "inconclusivo"
    # ponto: acima_breakeven e comparacao do ponto, nao do intervalo
    assert ab.cortes(_ops(57, 43))["total"]["acima_breakeven"] is False
    assert ab.cortes(_ops(58, 42))["total"]["acima_breakeven"] is True
    assert ab.cortes(_ops(58, 42))["total"]["conclusao"] == "inconclusivo"


def test_empate_fora_da_contagem():
    ops = _ops(10, 10) + [_op(resultado="empate") for _ in range(3)]
    rel = ab.cortes(ops)
    assert rel["total"]["n"] == 20
    assert rel["total"]["empates"] == 3
    assert rel["total"]["wins"] == 10


def test_op_invalida_ignorada_e_contada():
    ops = _ops(10, 10)
    ops.append({"symbol": "frxEURUSD", "result": "win"})  # sem payout
    ops.append(_op(payout=0.5))  # payout invalido
    ops.append(_op(resultado="talvez"))  # resultado invalido
    ops.append(_op(symbol=""))  # simbolo vazio
    rel = ab.cortes(ops)
    assert rel["total"]["n"] == 20
    assert rel["ignoradas"] == 4


def test_amostra_insuficiente_limite_30():
    assert ab.cortes(_ops(15, 14))["total"]["amostra_insuficiente"] is True
    assert ab.cortes(_ops(15, 15))["total"]["amostra_insuficiente"] is False
    assert ab.cortes(_ops(15, 14))["total"]["n"] == 29
    assert ab.cortes(_ops(15, 15))["total"]["n"] == 30


def test_por_hora_e_por_par():
    ops = _ops(4, 1, symbol="frxEURUSD", hora=9)
    ops += _ops(1, 4, symbol="frxGBPUSD", hora=21)
    rel = ab.cortes(ops, pares=["frxEURUSD", "frxGBPUSD", "frxAUDUSD"])
    assert rel["por_hora"]["09"]["n"] == 5
    assert rel["por_hora"]["09"]["wins"] == 4
    assert rel["por_hora"]["21"]["n"] == 5
    assert rel["por_hora"]["21"]["wins"] == 1
    assert rel["por_par"]["frxEURUSD"]["n"] == 5
    assert rel["por_par"]["frxGBPUSD"]["n"] == 5
    # par esperado sem operacao = sem_amostra, nao some
    assert rel["por_par"]["frxAUDUSD"]["conclusao"] == "sem_amostra"
    assert rel["por_par"]["frxAUDUSD"]["n"] == 0
    # soma dos baldes por par = total; por hora tambem
    assert sum(b["n"] for b in rel["por_par"].values()) == 10
    assert sum(b["n"] for b in rel["por_hora"].values()) == 10


def test_hora_da_epoch_quando_sem_hora_brt():
    # epoch 1780679700 = 2026-06-05 17:15 UTC = 14:15 BRT
    op = {"symbol": "frxEURUSD", "result": "win", "payout": 1.75,
          "epoch": 1780679700}
    rel = ab.cortes([op])
    assert rel["por_hora"]["14"]["n"] == 1
    assert rel["total"]["n"] == 1


def test_pipeline_fixture_sintetica():
    """Replay na fixture SINTETICA (seed 42): pipeline real, dado falso.

    Valores dourados conferidos contra test_backtest.py (n=276,
    wins=125, losses=151, empates=4, pnl -57.25).
    """
    from analysis import candles as dl
    from engine.backtest.backtest_m15 import candles_de_json, simula_par

    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert doc["sintetica"] is True
    rows = dl.valida_candles(doc["candles"])
    ops = simula_par("frxEURUSD", candles_de_json("frxEURUSD", rows))
    rel = ab.cortes(ops, pares=["frxEURUSD"])
    total = rel["total"]
    assert (total["n"], total["wins"], total["losses"],
            total["empates"]) == (276, 125, 151, 4)
    assert total["profit_total"] == pytest.approx(-57.25)
    assert total["acerto"] == pytest.approx(125 / 276)
    assert total["breakeven"] == pytest.approx(1 / 1.75)
    assert total["conclusao"] == "abaixo"
    assert rel["por_par"]["frxEURUSD"]["n"] == 276
    assert sum(b["n"] for b in rel["por_hora"].values()) == 276
    # o markdown gera sem erro, cita a conclusao e traz as 24 horas
    md = ab.relatorio_markdown(rel)
    assert "abaixo" in md
    assert "## Por hora (BRT)" in md
    assert "| 00 |" in md and "| 23 |" in md


def test_relatorio_real_commitado_consistente():
    """O relatorio real commitado bate internamente (soma, IC, conclusao)."""
    assert RELATORIO_REAL.is_file(), "relatorio real nao gerado"
    rel = json.loads(RELATORIO_REAL.read_text(encoding="utf-8"))
    assert rel["schema_version"] == ab.SCHEMA_VERSION
    total = rel["total"]
    assert total["n"] > 0
    assert sum(b["n"] for b in rel["por_par"].values()) == total["n"]
    assert sum(b["n"] for b in rel["por_hora"].values()) == total["n"]
    assert sum(b["n"] for b in rel["por_payout"].values()) == total["n"]
    for tabela in (rel["por_par"], rel["por_hora"], rel["por_payout"]):
        for chave, b in tabela.items():
            if b["n"] == 0:
                assert b["conclusao"] == "sem_amostra"
                continue
            assert b["ic_inf"] <= b["acerto"] <= b["ic_sup"]
            if b["conclusao"] == "acima":
                assert b["ic_inf"] > b["breakeven"]
            elif b["conclusao"] == "abaixo":
                assert b["ic_sup"] < b["breakeven"]
            elif b["conclusao"] == "inconclusivo":
                assert b["ic_inf"] <= b["breakeven"] <= b["ic_sup"]
    assert total["acerto"] == pytest.approx(
        total["wins"] / total["n"])
    assert rel["pares_sem_dados"] == sorted(
        s for s, b in rel["por_par"].items() if b["n"] == 0)
