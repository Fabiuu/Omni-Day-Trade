"""Testes do walk-forward sem vazamento (item 25).

Janelas mensais cronologicas (treino = tudo antes, teste = o mes),
cada janela avaliada com o backtest deterministico do motor. Ops
sinteticas deterministas para a conta e para o split; replay sobre a
fixture SINTETICA do item 4 (seed 42, nunca dado real) para o
pipeline; consistencia do relatorio real commitado em analysis/.
"""
import calendar
import json
from pathlib import Path

import pytest

from analysis import walk_forward as wf

RELATORIO_REAL = (
    Path(__file__).resolve().parents[2]
    / "analysis" / "relatorio-walk-forward-20261210.json"
)
FIXTURE = Path(__file__).parent / "fixtures" / "candles_frxEURUSD.json"
AMOSTRA_MINIMA = 30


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
    janelas = wf.janelas_mensais(primeiro, ultimo)
    assert [j["rotulo"] for j in janelas] == ["2026-01", "2026-02",
                                              "2026-03"]
    assert janelas[0]["inicio"] == primeiro
    assert janelas[0]["parcial"] is True  # comeca no meio do mes
    assert janelas[1]["inicio"] == _epoch(2026, 2, 1)
    assert janelas[1]["fim"] == _epoch(2026, 3, 1)
    assert janelas[1]["parcial"] is False  # mes inteiro
    assert janelas[2]["fim"] == ultimo
    assert janelas[2]["parcial"] is True  # termina no meio do mes
    for a, b in zip(janelas, janelas[1:]):
        assert a["fim"] == b["inicio"]  # sem buraco, sem sobreposicao


def test_janelas_mensais_mes_unico():
    primeiro = _epoch(2026, 5, 3)
    ultimo = _epoch(2026, 5, 20)
    janelas = wf.janelas_mensais(primeiro, ultimo)
    assert len(janelas) == 1
    assert janelas[0]["rotulo"] == "2026-05"
    assert janelas[0]["inicio"] == primeiro
    assert janelas[0]["fim"] == ultimo
    assert janelas[0]["parcial"] is True


def test_janelas_mensais_intervalo_invalido():
    with pytest.raises(ValueError):
        wf.janelas_mensais(_epoch(2026, 2, 1), _epoch(2026, 1, 1))
    with pytest.raises(ValueError):
        wf.janelas_mensais(_epoch(2026, 2, 1), _epoch(2026, 2, 1))


def test_sem_vazamento_janela_stub():
    """A janela so recebe candles com epoch < fim; ops fora sao excluidas.

    O stub registra o maior epoch visto (barreira: nunca ve o futuro)
    e confirma que recebeu o prefixo de aquecimento (passado).
    """
    inicio = _epoch(2026, 2, 1)
    fim = _epoch(2026, 3, 1)
    visto = {"max_epoch": 0, "recebeu_antes": False, "n_velas": 0}

    def stub(symbol, candles, *, payout=1.75, stake=1.0):
        for c in candles:
            visto["max_epoch"] = max(visto["max_epoch"], c.epoch)
            if c.epoch < inicio:
                visto["recebeu_antes"] = True
        visto["n_velas"] = len(candles)
        # devolve ops dentro E fora da janela: o modulo tem que filtrar
        return ([_op(inicio - 900, "win", symbol)] +
                [_op(inicio + 900, "win", symbol)] +
                [_op(fim - 900, "loss", symbol)] +
                [_op(fim + 900, "win", symbol)])

    from engine.models import Candle
    velas = []
    epoch = inicio - 300 * 900  # 300 velas de aquecimento antes
    for _ in range(300 + 96 * 28):  # aquecimento + ~28 dias
        velas.append(Candle(symbol="frxEURUSD", granularity_s=900,
                            epoch=epoch, open=1.0, high=1.0, low=1.0,
                            close=1.0))
        epoch += 900
    # corta o que passa do fim (a janela nao pode ver o futuro)
    velas = [c for c in velas if c.epoch < fim]
    ops = wf.rodar_janela({"frxEURUSD": velas}, inicio, fim, simula=stub)
    assert visto["max_epoch"] < fim  # nunca viu candle apos o fim
    assert visto["recebeu_antes"] is True  # aquecimento (passado) presente
    assert visto["n_velas"] <= 250 + 96 * 28 + 1  # aquecimento limitado
    assert [o["epoch"] for o in ops] == [inicio + 900, fim - 900]
    assert all(inicio <= o["epoch"] < fim for o in ops)


def test_treino_so_passado_e_soma_janelas():
    """Treino = so ops antes da janela; soma dos testes = total_teste."""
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
    rel = wf.walk_forward({"frxEURUSD": velas}, simula=stub)
    assert [j["rotulo"] for j in rel["janelas"]] == ["2026-01", "2026-02",
                                                    "2026-03"]
    jan_j, fev_j, mar_j = rel["janelas"]
    assert jan_j["treino"]["conclusao"] == "sem_amostra"  # nada antes
    assert fev_j["treino"]["n"] == jan_j["teste"]["n"]  # treino = jan
    assert mar_j["treino"]["n"] == (jan_j["teste"]["n"] +
                                    fev_j["teste"]["n"])
    soma_n = sum(j["teste"]["n"] for j in rel["janelas"])
    assert soma_n == rel["total_teste"]["n"]
    soma_wins = sum(j["teste"]["wins"] for j in rel["janelas"])
    assert soma_wins == rel["total_teste"]["wins"]
    # nenhuma op contada em duas janelas: soma = total (sem duplicata)
    assert rel["total_teste"]["n"] <= rel["total_full"]["n"]


def test_finaliza_conclusao_intervalo():
    """Mesma regra do item 24: conclusao pelo intervalo, nao pelo ponto."""
    assert wf._finaliza(_balde_ops(95, 5))["conclusao"] == "acima"
    assert wf._finaliza(_balde_ops(5, 95))["conclusao"] == "abaixo"
    assert wf._finaliza(_balde_ops(57, 43))["conclusao"] == "inconclusivo"
    vazio = wf._finaliza({"n": 0, "wins": 0, "losses": 0, "empates": 0,
                          "profit_total": 0.0, "payout_soma": 0.0})
    assert vazio["conclusao"] == "sem_amostra"
    assert vazio["acerto"] is None and vazio["ic_inf"] is None
    assert vazio["breakeven"] is None
    assert wf._finaliza(_balde_ops(15, 10))["amostra_insuficiente"] is True
    assert wf._finaliza(_balde_ops(20, 10))["amostra_insuficiente"] is False


def test_regra_balde_compartilhada_com_item24():
    """Item 25 usa a regra de balde do item 24, nao uma copia.

    Se alguem reduplicar _balde/_soma/_finaliza aqui, este teste
    quebra — a fonte unica e analysis.acerto_breakeven.
    """
    from analysis import acerto_breakeven as ab
    assert wf._balde is ab.novo_balde
    assert wf._soma is ab.soma_op
    assert wf._finaliza is ab.finaliza_balde
    assert wf.AMOSTRA_MINIMA == ab.AMOSTRA_MINIMA == 30


def _balde_ops(n_win, n_loss):
    balde = {"n": 0, "wins": 0, "losses": 0, "empates": 0,
             "profit_total": 0.0, "payout_soma": 0.0}
    for _ in range(n_win):
        balde["n"] += 1
        balde["wins"] += 1
        balde["profit_total"] += 0.75
        balde["payout_soma"] += 1.75
    for _ in range(n_loss):
        balde["n"] += 1
        balde["losses"] += 1
        balde["profit_total"] -= 1.0
        balde["payout_soma"] += 1.75
    return balde


def test_replay_fixture_sintetica():
    """Fixture sintetica (seed 42): 1 janela, teste == total (mesmo input)."""
    dados = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert dados["sintetica"] is True
    from engine.backtest.backtest_m15 import candles_de_json
    velas = candles_de_json("frxEURUSD", dados["candles"])
    rel = wf.walk_forward({"frxEURUSD": velas})
    assert len(rel["janelas"]) == 1
    jan = rel["janelas"][0]
    assert jan["rotulo"] == "2026-01"
    assert jan["treino"]["conclusao"] == "sem_amostra"
    # mesmo input (300 velas, janela cobre tudo) => teste == total exato
    assert jan["teste"]["n"] == rel["total_full"]["n"]
    assert jan["teste"]["wins"] == rel["total_full"]["wins"]
    assert jan["teste"]["n"] == rel["total_teste"]["n"]
    assert rel["diferenca_aquecimento"]["n"] == 0
    # nenhuma op da janela sai do mes: roda a janela direto e confere
    ops = wf.rodar_janela({"frxEURUSD": velas}, _epoch(2026, 1, 1),
                          _epoch(2026, 2, 1))
    assert ops and all(_epoch(2026, 1, 1) <= o["epoch"] < _epoch(2026, 2, 1)
                       for o in ops)


def test_consistencia_relatorio_real():
    """Relatorio real commitado: somas batem, conclusoes validas."""
    rel = json.loads(RELATORIO_REAL.read_text(encoding="utf-8"))
    assert rel["schema_version"] == 1
    validas = {"acima", "abaixo", "inconclusivo", "sem_amostra"}
    soma_n = sum(j["teste"]["n"] for j in rel["janelas"])
    soma_wins = sum(j["teste"]["wins"] for j in rel["janelas"])
    assert soma_n == rel["total_teste"]["n"]
    assert soma_wins == rel["total_teste"]["wins"]
    assert rel["total_teste"]["n"] > 0
    for j in rel["janelas"]:
        assert j["teste"]["conclusao"] in validas
        assert j["treino"]["conclusao"] in validas
        assert j["teste"]["n"] >= 0
        assert j["inicio"] < j["fim"]
    # janelas em ordem, sem buraco
    for a, b in zip(rel["janelas"], rel["janelas"][1:]):
        assert a["fim"] == b["inicio"]
    # aquecimento nao some com ops: diferenca pequena vs total full
    total_full = rel["total_full"]["n"]
    dif = abs(rel["diferenca_aquecimento"]["n"])
    assert dif <= max(10, total_full // 100)  # <=1% (ou 10 ops)
    # estabilidade: contagem de conclusoes fecha com o numero de janelas
    est = rel["estabilidade"]
    assert (est["meses_acima"] + est["meses_abaixo"] +
            est["meses_inconclusivos"] + est["meses_sem_amostra"]
            ) == len(rel["janelas"])
    # pares ausentes: documentados, nunca contados como zero
    assert rel["pares_ausentes"] == ["frxUSDMXN", "frxUSDPLN"]
    assert "buraco_fora_de_fim_de_semana" in rel["pares_ausentes_motivo"]
