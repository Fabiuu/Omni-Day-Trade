"""Walk-forward sem vazamento (item 25).

Valida se o resultado do backtest offline (item 4) se mantem ao
longo do tempo: a janela de candles e dividida em meses corridos
(UTC) e, em cada mes (janela de teste), o backtest deterministico do
motor roda de novo, do zero, so com os dados daquele mes. O treino
de cada janela e a referencia acumulada (tudo antes da janela) e
nunca e usado para ajustar nada — a estrategia e fixa.

    python3 analysis/walk_forward.py --candles <dir> --saida <dir>
        [--pares frxEURUSD,...] [--stake 1.0] [--payout 1.75]

Escreve `relatorio.json` + `relatorio.md` em `--saida`. Saida 0 = ok,
1 = erro de dados, 2 = argumentos invalidos.

BARREIRA ANTI-VAZAMENTO (explicita; e o ponto do item):
1. A janela de teste NUNCA le candle com epoch >= fim: o corte e
   feito antes de chamar o simula_par (o modulo so recebe candles
   com epoch < fim).
2. So contam as ops com epoch dentro da janela ([inicio, fim)).
   Op do prefixo de aquecimento so entra se o fecho dela cair na
   janela (o trade expira na janela; o sinal usou so passado).
3. Prefixo de aquecimento: ate AQUECIMENTO (250) candles ANTES do
   inicio da janela, so para aquecer os indicadores (RSI/ADX/Bollinger
   precisam de historico). E passado puro, disponivel no inicio da
   janela; nenhuma op dele e contada fora da janela.
4. Nenhum parametro e ajustado em lugar nenhum: o simula_par e fixo
   (mesma logica do motor). O treino e referencia acumulada, nao
   calibracao — nada do teste volta para o treino.
5. O treino de cada janela usa SO ops com epoch < inicio (passado
   estrito). Nenhuma op e contada em duas janelas.

Consequencia honesta do desenho: o total das janelas pode diferir
um pouco do total da corrida unica (item 24), porque os indicadores
recomecam em cada janela com so 250 candles de aquecimento. A
diferenca e medida e registrada em 'diferenca_aquecimento' — ela
mede a sensibilidade ao aquecimento, nao e erro escondido.

Regra de balde (identica a do item 24, `analysis/acerto_breakeven.py`,
cujo modulo vive na PR #315 ainda nao mergeada — por isso a conta e
duplicada aqui em vez de importada; breakeven e Wilson sao REUSADOS
de `engine.storage.medidor_estatistica`, ponto unico de
normalizacao): breakeven = 1 / payout TOTAL medio do balde; IC de
Wilson a 95%; conclusao usa o INTERVALO ('acima'/'abaixo' so com o
IC inteiro de um lado do breakeven; 'inconclusivo' se cruzar;
'sem_amostra' se n == 0); amostra_insuficiente: n < AMOSTRA_MINIMA
(30). Empate de fecho = devolucao, fora da contagem de n.

Deterministico: mesma entrada => mesma saida (chaves ordenadas, sem
relogio no relatorio). Resultado historico, NAO e garantia; nunca
entra no aprendizado.
"""
from __future__ import annotations

import argparse
import bisect
import calendar
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

from analysis import candles as dl
from engine.backtest.backtest_m15 import (DURACAO_S, candles_de_json,
                                          simula_par)
from engine.backtest.job import PARES_25
from engine.backtest.payout_map import PAYOUT_PADRAO
from engine.storage.medidor_estatistica import breakeven, wilson

SCHEMA_VERSION = 1
AMOSTRA_MINIMA = 30
AQUECIMENTO = 250  # candles de historico antes de cada janela
STAKE_PADRAO = 1.0


def janelas_mensais(primeiro: int, ultimo: int) -> list:
    """Meses corridos (UTC) cobrindo [primeiro, ultimo), sem buraco.

    Cada janela: {'rotulo': 'YYYY-MM', 'inicio', 'fim', 'parcial'}.
    A primeira/ultima sao parciais quando o intervalo nao comeca/termina
    no dia 1. `primeiro` precisa ser < `ultimo` (senao ValueError).
    """
    if not (type(primeiro) is int and type(ultimo) is int):
        raise ValueError("epoch_invalido")
    if primeiro >= ultimo:
        raise ValueError("intervalo_invalido")
    inicio_dt = datetime.fromtimestamp(primeiro, tz=timezone.utc)
    janelas = []
    ano, mes = inicio_dt.year, inicio_dt.month
    while True:
        mes_inicio = calendar.timegm((ano, mes, 1, 0, 0, 0, 0, 0, 0))
        if mes == 12:
            prox_ano, prox_mes = ano + 1, 1
        else:
            prox_ano, prox_mes = ano, mes + 1
        mes_fim = calendar.timegm((prox_ano, prox_mes, 1, 0, 0, 0, 0, 0, 0))
        ini = max(primeiro, mes_inicio)
        fim = min(ultimo, mes_fim)
        if ini < fim:
            janelas.append({"rotulo": "%04d-%02d" % (ano, mes),
                            "inicio": ini, "fim": fim,
                            "parcial": (ini != mes_inicio or
                                        fim != mes_fim)})
        if mes_fim >= ultimo:
            break
        ano, mes = prox_ano, prox_mes
    return janelas


def _valida_op(op):
    """Op normalizada ou None (ignorada, fail-closed)."""
    if type(op) is not dict:
        return None
    symbol = op.get("symbol")
    resultado = op.get("result")
    if not symbol or type(symbol) is not str:
        return None
    if resultado not in ("win", "loss", "empate"):
        return None
    try:
        payout = float(op.get("payout"))
        pnl = float(op.get("pnl", 0.0))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(payout) or payout <= 1.0:
        return None
    if not math.isfinite(pnl):
        return None
    epoch = op.get("epoch")
    if type(epoch) is not int or epoch <= 0:
        try:
            epoch = int(epoch)
        except (TypeError, ValueError):
            return None
        if epoch <= 0:
            return None
    return {"symbol": symbol, "resultado": resultado, "payout": payout,
            "pnl": pnl, "epoch": epoch}


def _balde() -> dict:
    return {"n": 0, "wins": 0, "losses": 0, "empates": 0,
            "profit_total": 0.0, "payout_soma": 0.0}


def _soma(balde: dict, op: dict) -> None:
    if op["resultado"] == "empate":
        balde["empates"] += 1
        return
    balde["n"] += 1
    if op["resultado"] == "win":
        balde["wins"] += 1
    else:
        balde["losses"] += 1
    balde["profit_total"] += op["pnl"]
    balde["payout_soma"] += op["payout"]


def _finaliza(balde: dict) -> dict:
    """Balde -> metricas com IC de Wilson e conclusao por intervalo."""
    n = balde["n"]
    wins = balde["wins"]
    if n:
        acerto = wins / n
        be = breakeven(balde["payout_soma"] / n)
        lo, hi = wilson(wins, n)
        acima = acerto > be
        if lo > be:
            conclusao = "acima"
        elif hi < be:
            conclusao = "abaixo"
        else:
            conclusao = "inconclusivo"
    else:
        acerto = None
        be = None
        lo, hi = None, None
        acima = None
        conclusao = "sem_amostra"
    return {"n": n, "wins": wins, "losses": balde["losses"],
            "empates": balde["empates"],
            "profit_total": round(balde["profit_total"], 6),
            "acerto": acerto, "breakeven": be,
            "ic_inf": lo, "ic_sup": hi,
            "acima_breakeven": acima, "conclusao": conclusao,
            "amostra_insuficiente": n < AMOSTRA_MINIMA}


def _finaliza_ops(ops: list) -> dict:
    """Finaliza uma lista de ops (formato do simula_par)."""
    balde = _balde()
    ignoradas = 0
    for op in ops:
        norm = _valida_op(op)
        if norm is None:
            ignoradas += 1
            continue
        _soma(balde, norm)
    out = _finaliza(balde)
    out["ignoradas"] = ignoradas
    return out


def rodar_janela(candles_por_par, inicio: int, fim: int, *,
                 simula=simula_par, payout=PAYOUT_PADRAO,
                 stake=STAKE_PADRAO) -> list:
    """Ops da janela [inicio, fim) por par, sem vazamento.

    Para cada par: corta os candles em epoch < fim (nunca ve o futuro),
    pega ate AQUECIMENTO candles antes do inicio (aquecimento dos
    indicadores, passado puro) e roda o simula. So voltam as ops com
    epoch dentro da janela. `simula` e injetavel nos testes.
    """
    if inicio >= fim:
        raise ValueError("janela_invalida")
    ops = []
    for symbol in sorted(candles_por_par):
        velas = sorted(candles_por_par[symbol], key=lambda c: c.epoch)
        antes = [c for c in velas if c.epoch < fim]
        epochs = [c.epoch for c in antes]
        idx = bisect.bisect_left(epochs, inicio)
        corte = antes[max(0, idx - AQUECIMENTO):]
        for op in simula(symbol, corte, payout=payout, stake=stake):
            if type(op) is dict and inicio <= op.get("epoch", -1) < fim:
                ops.append(op)
    return ops


def walk_forward(candles_por_par, *, simula=simula_par,
                 payout=PAYOUT_PADRAO, stake=STAKE_PADRAO) -> dict:
    """Walk-forward mensal: treino acumulado + teste por janela."""
    if stake <= 0:
        raise ValueError("stake_invalida")
    if payout <= 1.0:
        raise ValueError("payout_invalido")
    pares = sorted(candles_por_par)
    if not pares:
        raise ValueError("sem_velas")
    todas_velas = [c for s in pares for c in candles_por_par[s]]
    if not todas_velas:
        raise ValueError("sem_velas")
    primeiro = min(c.epoch for c in todas_velas)
    ultimo = max(c.epoch for c in todas_velas) + DURACAO_S
    # Corrida unica de referencia (igual ao item 24): treino acumulado
    # e total_full saem dela; ela e causal (sinal so usa passado), por
    # isso filtrar por epoch nao vaza futuro.
    ops_totais = []
    for s in pares:
        ops_totais.extend(simula(s, sorted(candles_por_par[s],
                                           key=lambda c: c.epoch),
                                 payout=payout, stake=stake))
    janelas = []
    ops_teste_todas = []
    for j in janelas_mensais(primeiro, ultimo):
        inicio, fim = j["inicio"], j["fim"]
        treino = _finaliza_ops([o for o in ops_totais
                                if o.get("epoch", -1) < inicio])
        teste_ops = rodar_janela(candles_por_par, inicio, fim,
                                 simula=simula, payout=payout, stake=stake)
        teste = _finaliza_ops(teste_ops)
        ops_teste_todas.extend(teste_ops)
        janelas.append({"rotulo": j["rotulo"], "inicio": inicio,
                        "fim": fim, "parcial": j["parcial"],
                        "treino": treino, "teste": teste})
    total_teste = _finaliza_ops(ops_teste_todas)
    total_full = _finaliza_ops(ops_totais)
    est = {"meses_acima": 0, "meses_abaixo": 0, "meses_inconclusivos": 0,
           "meses_sem_amostra": 0}
    for j in janelas:
        c = j["teste"]["conclusao"]
        if c == "acima":
            est["meses_acima"] += 1
        elif c == "abaixo":
            est["meses_abaixo"] += 1
        elif c == "inconclusivo":
            est["meses_inconclusivos"] += 1
        else:
            est["meses_sem_amostra"] += 1
    return {
        "schema_version": SCHEMA_VERSION,
        "janelas": janelas,
        "total_teste": total_teste,
        "total_full": total_full,
        "diferenca_aquecimento": {
            "n": total_teste["n"] - total_full["n"],
            "wins": total_teste["wins"] - total_full["wins"],
            "nota": ("total das janelas menos total da corrida unica; "
                     "diferente de zero so pelo aquecimento dos "
                     "indicadores em cada janela (250 velas), nunca por "
                     "vazamento: nenhuma janela le candle apos o fim.")},
        "estabilidade": est,
        "pares_sem_dados": sorted(
            s for s in pares
            if not [o for o in ops_totais if o.get("symbol") == s]),
        "notas": [
            "janela de teste = mes corrido (UTC); treino = tudo antes.",
            "barreira: janela so le candles com epoch < fim; so contam "
            "ops com epoch na janela; aquecimento de %d velas antes do "
            "inicio, passado puro." % AQUECIMENTO,
            "nenhum parametro ajustado: simula_par fixo; treino e "
            "referencia, nunca calibracao.",
            "breakeven = 1 / payout TOTAL medio do balde; IC = Wilson a "
            "95%% (medidor_estatistica.wilson).",
            "conclusao usa o intervalo: 'acima'/'abaixo' so com o IC "
            "inteiro de um lado do breakeven; 'inconclusivo' se cruzar.",
            "amostra_insuficiente: n < %d; o numero continua exibido." % (
                AMOSTRA_MINIMA),
            "empate de fecho = devolucao, fora da contagem de n.",
        ],
    }


def gerar_relatorio(diretorio_candles, pares=None, stake=STAKE_PADRAO,
                    payout=PAYOUT_PADRAO):
    """Roda o walk-forward offline e devolve o relatorio (dict)."""
    if stake <= 0:
        raise ValueError("stake_invalida")
    if payout <= 1.0:
        raise ValueError("payout_invalido")
    diretorio = Path(diretorio_candles)
    if not diretorio.is_dir():
        raise ValueError("diretorio_candles_ausente")
    if pares is None:
        presentes = [p.stem for p in sorted(diretorio.glob("*.json"))]
        pares = [s for s in PARES_25 if s in presentes]
    if not pares:
        raise ValueError("sem_velas")
    desconhecidos = [s for s in pares if s not in PARES_25]
    if desconhecidos:
        raise ValueError("par_desconhecido: %s" % ",".join(desconhecidos))
    candles = {}
    for s in pares:
        rows = dl.carrega_candles(diretorio, s)  # invalido = erro
        candles[s] = candles_de_json(s, rows)
    rel = walk_forward(candles, payout=payout, stake=stake)
    rel["pares_ausentes"] = sorted(s for s in PARES_25 if s not in pares)
    rel["pares_ausentes_motivo"] = (
        "pares sem arquivo no diretorio de candles (download fail-closed "
        "em buraco_fora_de_fim_de_semana na Deriv; nenhum candle "
        "inventado; fora do relatorio, nao contados como zero)")
    epochs = [c.epoch for v in candles.values() for c in v]
    primeiro, ultimo = min(epochs), max(epochs)

    def _iso(epoch):
        return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC")

    rel["payout"] = payout
    rel["payout_convencao"] = "TOTAL"
    rel["stake"] = stake
    rel["fonte"] = ("candles M15 baixados da Deriv publica "
                    "(wss api.derivws.com) + backtest deterministico do "
                    "motor, um por janela; janela em 'janela'")
    rel["janela"] = {"primeiro_epoch": primeiro, "ultimo_epoch": ultimo,
                     "primeiro": _iso(primeiro), "ultimo": _iso(ultimo)}
    rel["notas"] = (["entrada na abertura do candle seguinte ao sinal, "
                     "expiracao de 15 min (fecho desse candle).",
                     "fora: agentes LLM, Atlas e TimeMachine.",
                     "resultado historico, NAO e garantia; nunca entra "
                     "no aprendizado."]
                    + rel["notas"])
    return rel


def relatorio_markdown(rel: dict) -> str:
    """Versao legivel do relatorio (deterministica, sem relogio)."""

    def _num(x, fmt="%.4f"):
        return "-" if x is None else fmt % x

    def _ic(b):
        if b["ic_inf"] is None:
            return "-"
        return "[%.4f, %.4f]" % (b["ic_inf"], b["ic_sup"])

    def _linha(nome, b):
        return ("| %s | %d | %d | %s | %s | %s | %s | %s |" % (
            nome, b["n"], b["wins"], _num(b["acerto"]),
            _num(b["breakeven"]), _ic(b), b["conclusao"],
            "sim" if b["amostra_insuficiente"] else "nao"))

    cab = ("| janela | n | wins | acerto | breakeven | IC 95% Wilson "
           "| conclusao | amostra_insuficiente |")
    sep = "|---|---:|---:|---:|---:|---:|---|---:|"
    out = ["# Walk-forward sem vazamento (item 25)", ""]
    if "janela" in rel:
        out += ["janela: %s a %s" % (rel["janela"]["primeiro"],
                                     rel["janela"]["ultimo"]),
                "payout TOTAL %.2f, stake %.2f" % (rel["payout"],
                                                   rel["stake"]),
                ""]
    out += ["## Teste por mes (treino acumulado antes)", "", cab, sep]
    for j in rel["janelas"]:
        t = j["teste"]
        tr = j["treino"]
        out.append(_linha("%s%s (treino n=%d, acerto %s)" % (
            j["rotulo"], " parcial" if j["parcial"] else "",
            tr["n"], _num(tr["acerto"])), t))
    out += ["", "## Totais", "", cab, sep,
            _linha("TOTAL teste (soma das janelas)", rel["total_teste"]),
            _linha("TOTAL corrida unica (referencia)",
                   rel["total_full"]), ""]
    dif = rel["diferenca_aquecimento"]
    out.append("diferenca aquecimento (teste - unica): n=%d, wins=%d" % (
        dif["n"], dif["wins"]))
    est = rel["estabilidade"]
    out.append("estabilidade: %d acima, %d abaixo, %d inconclusivos, "
               "%d sem amostra (de %d janelas)" % (
                   est["meses_acima"], est["meses_abaixo"],
                   est["meses_inconclusivos"], est["meses_sem_amostra"],
                   len(rel["janelas"])))
    out += ["", "## Notas", ""]
    out += ["- " + nota for nota in rel["notas"]]
    if rel["pares_sem_dados"]:
        out.append("- sem dados suficientes: "
                   + ", ".join(rel["pares_sem_dados"]))
    if rel.get("pares_ausentes"):
        out.append("- pares ausentes (sem arquivo de candles): "
                   + ", ".join(rel["pares_ausentes"]) + " — "
                   + rel.get("pares_ausentes_motivo", ""))
    out.append("")
    return "\n".join(out)


def main(argv=None) -> int:
    """CLI: python3 analysis/walk_forward.py --candles DIR --saida DIR.

    Escreve relatorio.json + relatorio.md em --saida. Saida 0 = ok,
    1 = erro de dados, 2 = argumentos invalidos.
    """
    parser = argparse.ArgumentParser(
        description="Walk-forward mensal sem vazamento (item 25).")
    parser.add_argument("--candles", required=True,
                        help="diretorio com <symbol>.json (analysis/dados/)")
    parser.add_argument("--saida", default="./walk-forward-relatorio",
                        help="diretorio de saida (criado se faltar)")
    parser.add_argument("--pares", default=None,
                        help="pares separados por virgula (padrao: os 25 "
                             "presentes no diretorio, na ordem do motor)")
    parser.add_argument("--stake", type=float, default=STAKE_PADRAO,
                        help="stake fixa por trade (padrao: 1.0)")
    parser.add_argument("--payout", type=float, default=PAYOUT_PADRAO,
                        help="payout TOTAL (padrao: 1.75)")
    args = parser.parse_args(argv)
    pares = None
    if args.pares is not None:
        pares = [p.strip() for p in args.pares.split(",") if p.strip()]
        if not pares or any(p not in PARES_25 for p in pares):
            print("walk-forward: erro: par desconhecido "
                  "(use PARES_25 do motor)", file=sys.stderr)
            return 2
    if args.stake <= 0:
        print("walk-forward: erro: --stake precisa ser positiva",
              file=sys.stderr)
        return 2
    if args.payout <= 1.0:
        print("walk-forward: erro: --payout precisa ser > 1.0",
              file=sys.stderr)
        return 2
    try:
        rel = gerar_relatorio(args.candles, pares=pares, stake=args.stake,
                              payout=args.payout)
    except (ValueError, OSError) as exc:
        print("walk-forward: erro: %s" % exc, file=sys.stderr)
        return 1
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / "relatorio.json").write_text(
        json.dumps(rel, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8")
    (saida / "relatorio.md").write_text(relatorio_markdown(rel),
                                        encoding="utf-8")
    t = rel["total_teste"]
    print("walk-forward: %d janelas, teste n=%d (acerto %s, breakeven %s, "
          "conclusao %s) em %s"
          % (len(rel["janelas"]), t["n"],
             ("%.4f" % t["acerto"]) if t["acerto"] is not None else "-",
             ("%.4f" % t["breakeven"]) if t["breakeven"] is not None else "-",
             t["conclusao"], saida))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
