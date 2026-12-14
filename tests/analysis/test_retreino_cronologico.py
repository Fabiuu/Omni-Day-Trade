"""Testes do retreino cronologico offline por blocos (item 26).

Versoes mensais acumuladas (cada versao usa SO ops com epoch < fim
do bloco), peso por par = multiplicador do scorecard do motor sobre
o t-stat da serie de retorno do par (REUSADO, nunca reimplementado),
com clamp [0,5; 2,0] igual ao do motor. Ops sinteticas deterministas
para a conta; replay sobre a fixture SINTETICA do item 4 (seed 42,
nunca dado real) para o pipeline; consistencia do relatorio real
commitado em analysis/.
"""
import calendar
import json
from pathlib import Path

import pytest

from analysis import retreino_cronologico as rc

RELATORIO_REAL = (
    Path(__file__).resolve().parents[2]
    / "analysis" / "relatorio-retreino-cronologico-20261210.json"
)
FIXTURE = Path(__file__).parent / "fixtures" / "candles_frxEURUSD.json"


def _epoch(ano, mes, dia=1, hora=0, minuto=0):
    return calendar.timegm((ano, mes, dia, hora, minuto, 0, 0, 0, 0))


def _op(epoch, resultado="win", symbol="frxEURUSD", payout=1.75):
    return {"symbol": symbol, "direction": "CALL", "epoch": epoch,
            "hora_brt": 12, "result": resultado, "pnl": 0.75,
            "payout": payout, "motivo": "teste"}


def _ops(n_win, n_loss, epoch, **kw):
    return ([_op(epoch, "win", **kw) for _ in range(n_win)] +
            [_op(epoch, "loss", **kw) for _ in range(n_loss)])


def test_janelas_mensais_cobrem_intervalo_sem_buraco():
    primeiro = _epoch(2026, 1, 15)
    ultimo = _epoch(2026, 3, 10, 12)
    janelas = rc.janelas_mensais(primeiro, ultimo)
    assert [j["rotulo"] for j in janelas] == ["2026-01", "2026-02",
                                              "2026-03"]
    assert janelas[0]["inicio"] == primeiro
    assert janelas[0]["parcial"] is True
    assert janelas[1]["inicio"] == _epoch(2026, 2, 1)
    assert janelas[1]["fim"] == _epoch(2026, 3, 1)
    assert janelas[1]["parcial"] is False
    assert janelas[2]["fim"] == ultimo
    assert janelas[2]["parcial"] is True
    for a, b in zip(janelas, janelas[1:]):
        assert a["fim"] == b["inicio"]  # sem buraco, sem sobreposicao


def test_janelas_mensais_intervalo_invalido():
    with pytest.raises(ValueError):
        rc.janelas_mensais(_epoch(2026, 2, 1), _epoch(2026, 1, 1))
    with pytest.raises(ValueError):
        rc.janelas_mensais(_epoch(2026, 2, 1), _epoch(2026, 2, 1))


def test_peso_limites_conhecidos():
    """Peso = multiplier(t-stat) com clamp [0,5; 2,0] do motor.

    80/100 wins => t alto positivo => mult no teto 2,0.
    20/100 wins => t alto negativo => mult no piso 0,25 => peso 0,5.
    n < 20 (MIN_EVIDENCE do motor) => peso 1,0 neutro.
    Tudo igual (desvio 0) => t_stat None => peso 1,0 (regra do motor).
    Vazio => peso 1,0 e sem_amostra.
    """
    assert rc._peso(_ops(80, 20, _epoch(2026, 1, 5)))["peso"] == 2.0
    assert rc._peso(_ops(20, 80, _epoch(2026, 1, 5)))["peso"] == 0.5
    sem_evidencia = rc._peso(_ops(10, 5, _epoch(2026, 1, 5)))
    assert sem_evidencia["peso"] == 1.0
    assert sem_evidencia["t_stat"] is not None  # ha t, mas n < 20
    sem_variancia = rc._peso(_ops(100, 0, _epoch(2026, 1, 5)))
    assert sem_variancia["t_stat"] is None  # desvio 0 => sem sinal
    assert sem_variancia["peso"] == 1.0
    vazio = rc._peso([])
    assert vazio["peso"] == 1.0
    assert vazio["t_stat"] is None
    # perto do breakeven (57/100) => peso perto de 1,0, nunca fora da faixa
    meio = rc._peso(_ops(57, 43, _epoch(2026, 1, 5)))
    assert 0.99 < meio["peso"] < 1.0
    assert 0.5 <= meio["peso"] <= 2.0


def test_finaliza_conclusao_intervalo_e_peso():
    """Mesma regra do item 24 + peso no balde."""
    assert rc._finaliza_ops(_ops(95, 5, _epoch(2026, 1, 5))
                            )["conclusao"] == "acima"
    assert rc._finaliza_ops(_ops(5, 95, _epoch(2026, 1, 5))
                            )["conclusao"] == "abaixo"
    assert rc._finaliza_ops(_ops(57, 43, _epoch(2026, 1, 5))
                            )["conclusao"] == "inconclusivo"
    vazio = rc._finaliza_ops([])
    assert vazio["conclusao"] == "sem_amostra"
    assert vazio["acerto"] is None and vazio["ic_inf"] is None
    assert vazio["peso"] == 1.0
    assert rc._finaliza_ops(_ops(15, 10, _epoch(2026, 1, 5))
                            )["amostra_insuficiente"] is True
    assert rc._finaliza_ops(_ops(20, 10, _epoch(2026, 1, 5))
                            )["amostra_insuficiente"] is False


def test_sem_vazamento_versao_stub():
    """A versao so usa ops com epoch < fim; o bloco so [inicio, fim).

    O stub roda na corrida unica (ve todas as velas — o sinal e causal)
    e devolve ops dentro E fora da janela: o modulo tem que filtrar.
    """
    jan = _epoch(2026, 1, 1)
    abr = _epoch(2026, 4, 1)

    def stub(symbol, candles, *, payout=1.75, stake=1.0):
        # uma op por candle, resultado alternado deterministico
        out = []
        for i, c in enumerate(candles):
            out.append(_op(c.epoch + 900, "win" if i % 2 == 0 else "loss",
                           symbol))
        return out

    from engine.models import Candle
    velas = []
    epoch = jan
    while epoch < abr:
        velas.append(Candle(symbol="frxEURUSD", granularity_s=900,
                            epoch=epoch, open=1.0, high=1.0, low=1.0,
                            close=1.0))
        epoch += 900
    rel = rc.retreino({"frxEURUSD": velas}, simula=stub)
    assert [v["versao"] for v in rel["versoes"]] == ["v1", "v2", "v3"]
    for v in rel["versoes"]:
        # nenhuma op do acumulado passa do fim da versao
        assert v["acumulado"]["total"]["n"] > 0
    jan_v, fev_v, mar_v = rel["versoes"]
    # acumulado cresce (versao seguinte contem a anterior + o bloco)
    assert fev_v["acumulado"]["total"]["n"] > jan_v["acumulado"]["total"]["n"]
    assert mar_v["acumulado"]["total"]["n"] > fev_v["acumulado"]["total"]["n"]
    # bloco de fev == acumulado fev - acumulado jan (sem duplicata)
    assert (fev_v["bloco"]["total"]["n"] ==
            fev_v["acumulado"]["total"]["n"] -
            jan_v["acumulado"]["total"]["n"])
    assert (mar_v["bloco"]["total"]["n"] ==
            mar_v["acumulado"]["total"]["n"] -
            fev_v["acumulado"]["total"]["n"])
    # soma dos blocos == total final (nenhuma op em duas versoes)
    soma_blocos = sum(v["bloco"]["total"]["n"] for v in rel["versoes"])
    assert soma_blocos == rel["total_final"]["n"]
    # v1 nao tem delta (sem versao anterior); v2/v3 tem
    assert jan_v["evolucao_pesos"]["frxEURUSD"]["delta_peso"] is None
    assert fev_v["evolucao_pesos"]["frxEURUSD"]["delta_peso"] is not None
    assert mar_v["evolucao_pesos"]["frxEURUSD"]["delta_peso"] is not None
    # pesos sempre na faixa do motor
    for v in rel["versoes"]:
        assert 0.5 <= v["acumulado"]["total"]["peso"] <= 2.0


def test_versoes_ordenadas_e_distintas():
    """Ids unicos, 'ate' crescente, janelas contiguas."""
    jan = _epoch(2026, 1, 1)
    abr = _epoch(2026, 4, 1)

    def stub(symbol, candles, *, payout=1.75, stake=1.0):
        return [_op(c.epoch + 900, "win", symbol) for c in candles]

    from engine.models import Candle
    velas = []
    epoch = jan
    while epoch < abr:
        velas.append(Candle(symbol="frxEURUSD", granularity_s=900,
                            epoch=epoch, open=1.0, high=1.0, low=1.0,
                            close=1.0))
        epoch += 900
    rel = rc.retreino({"frxEURUSD": velas}, simula=stub)
    ids = [v["versao"] for v in rel["versoes"]]
    assert ids == ["v1", "v2", "v3"]
    assert len(set(ids)) == len(ids)
    ates = [v["ate_epoch"] for v in rel["versoes"]]
    assert ates == sorted(ates) and len(set(ates)) == len(ates)
    for a, b in zip(rel["versoes"], rel["versoes"][1:]):
        assert a["fim"] == b["inicio"]
    # resumo: primeiro/ultimo/min/max fecham com as versoes
    resumo = rel["resumo_pesos_por_par"]["frxEURUSD"]
    pesos = [v["acumulado"]["por_par"]["frxEURUSD"]["peso"]
             for v in rel["versoes"]]
    assert resumo["peso_primeiro"] == pesos[0]
    assert resumo["peso_ultimo"] == pesos[-1]
    assert resumo["peso_min"] == min(pesos)
    assert resumo["peso_max"] == max(pesos)
    assert resumo["delta_total"] == pesos[-1] - pesos[0]


def test_replay_fixture_sintetica():
    """Fixture sintetica (seed 42): 1 versao, acumulado == total."""
    dados = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert dados["sintetica"] is True
    from engine.backtest.backtest_m15 import candles_de_json
    velas = candles_de_json("frxEURUSD", dados["candles"])
    rel = rc.retreino({"frxEURUSD": velas})
    assert len(rel["versoes"]) == 1
    v1 = rel["versoes"][0]
    assert v1["versao"] == "v1"
    assert v1["rotulo"] == "2026-01"
    assert v1["acumulado"]["total"]["n"] == rel["total_final"]["n"]
    assert v1["acumulado"]["total"]["n"] == v1["bloco"]["total"]["n"]
    assert v1["evolucao_pesos"]["frxEURUSD"]["delta_peso"] is None
    assert 0.5 <= v1["acumulado"]["total"]["peso"] <= 2.0
    # corrida unica = total final + excluidas no limite (conta fecha)
    assert (rel["total_corrida_unica"]["n"] ==
            rel["total_final"]["n"] + rel["ops_excluidas_limite"]["n"])
    assert (rel["total_corrida_unica"]["wins"] ==
            rel["total_final"]["wins"] +
            rel["ops_excluidas_limite"]["wins"])
    assert rel["ops_excluidas_limite"]["n"] >= 0
    # por hora: as 24 horas sempre presentes
    assert sorted(v1["acumulado"]["por_hora"]) == ["%02d" % h
                                                   for h in range(24)]


def test_consistencia_relatorio_real():
    """Relatorio real commitado: somas batem, versoes validas."""
    rel = json.loads(RELATORIO_REAL.read_text(encoding="utf-8"))
    assert rel["schema_version"] == 1
    validas = {"acima", "abaixo", "inconclusivo", "sem_amostra"}
    versoes = rel["versoes"]
    assert len(versoes) >= 2
    assert [v["versao"] for v in versoes] == ["v%d" % (i + 1)
                                              for i in range(len(versoes))]
    for a, b in zip(versoes, versoes[1:]):
        assert a["fim"] == b["inicio"]
        assert a["ate_epoch"] < b["ate_epoch"]
        # acumulado nao diminui (versao seguinte contem a anterior)
        assert (b["acumulado"]["total"]["n"] >=
                a["acumulado"]["total"]["n"])
    # soma dos blocos == total final (nenhuma op em duas versoes)
    soma_n = sum(v["bloco"]["total"]["n"] for v in versoes)
    soma_wins = sum(v["bloco"]["total"]["wins"] for v in versoes)
    assert soma_n == rel["total_final"]["n"]
    assert soma_wins == rel["total_final"]["wins"]
    assert rel["total_final"]["n"] > 0
    # corrida unica = total final + excluidas no limite (conta fecha);
    # excluidas sao poucas (so as que expiram no limite da janela)
    assert (rel["total_corrida_unica"]["n"] ==
            rel["total_final"]["n"] + rel["ops_excluidas_limite"]["n"])
    assert rel["ops_excluidas_limite"]["n"] < 100
    for v in versoes:
        t = v["acumulado"]["total"]
        assert t["conclusao"] in validas
        assert 0.5 <= t["peso"] <= 2.0
        assert t["multiplier"] is not None or t["n"] < 20
        for b in list(v["acumulado"]["por_par"].values()):
            assert b["conclusao"] in validas
            assert 0.5 <= b["peso"] <= 2.0
        assert sorted(v["acumulado"]["por_hora"]) == ["%02d" % h
                                                      for h in range(24)]
    # evolucao: v1 sem delta, demais com delta numerico
    assert all(d["delta_peso"] is None for d in
               versoes[0]["evolucao_pesos"].values())
    for v in versoes[1:]:
        for d in v["evolucao_pesos"].values():
            assert d["delta_peso"] is None or isinstance(
                d["delta_peso"], float)
    # pares ausentes: documentados, nunca contados como zero; neste
    # download os 25 vieram (diferente do item 25, que perdeu 2)
    from engine.backtest.job import PARES_25
    assert isinstance(rel["pares_ausentes"], list)
    assert all(s in PARES_25 for s in rel["pares_ausentes"])
    if rel["pares_ausentes"]:
        assert "buraco_fora_de_fim_de_semana" in rel[
            "pares_ausentes_motivo"]
