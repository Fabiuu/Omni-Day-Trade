"""Relatorio acerto vs breakeven com intervalo e amostra (item 24).

Desdobra o resultado do backtest offline (item 4) por payout, par e
hora (BRT), com intervalo de Wilson a 95% e tamanho de amostra.
Analise pura, so leitura: le candles locais e roda a simulacao do
motor POR IMPORT, sem copiar a estrategia — igual a analysis/backtest.py.

    python3 analysis/acerto_breakeven.py --candles <dir> --saida <dir>
        [--pares frxEURUSD,...] [--stake 1.0] [--payout 1.75]

Escreve `relatorio.json` + `relatorio.md` em `--saida`. Saida 0 = ok,
1 = erro de dados, 2 = argumentos invalidos.

Entrada (ops no formato de `engine.backtest.backtest_m15.simula_par`):
symbol, direction, epoch, hora_brt, result ('win'/'loss'/'empate'),
pnl, payout, motivo. Op sem simbolo, sem resultado valido, sem
payout finito > 1 ou sem hora valida e ignorada (fail-closed,
contada em `ignoradas`). Empate sai da contagem de n e entra em
`empates` — igual ao backtest do motor (devolucao, fora da contagem).

Regras:
- breakeven e IC de Wilson sao REUSADOS de
  `engine.storage.medidor_estatistica` (ponto unico de normalizacao;
  nunca reimplementados aqui).
- regra de balde compartilhada: `novo_balde`/`soma_op`/`finaliza_balde`
  sao a fonte unica da conta (n, acerto, breakeven, IC Wilson,
  conclusao, amostra_insuficiente); `analysis.walk_forward` (item 25)
  importa daqui em vez de duplicar, e `analysis.retreino_cronologico`
  (item 26) faz o mesmo no follow-up da PR #319. `_valida_op` nao e
  compartilhada: cada modulo normaliza o que precisa (hora aqui,
  epoch no walk-forward) e so o balde e comum.
- breakeven do balde usa o payout MEDIO das ops liquidadas do balde
  (mesma conta de `engine.backtest.backtest_m15._agrega`).
- conclusao usa o INTERVALO, nao o ponto: 'acima' so se o IC inteiro
  estiver acima do breakeven; 'abaixo' so se o IC inteiro estiver
  abaixo; 'inconclusivo' se o IC cruzar o breakeven; 'sem_amostra'
  se n == 0 (acerto e IC ficam None: sem amostra nao ha intervalo,
  nunca inventa).
- amostra_insuficiente: n < AMOSTRA_MINIMA (30). O numero continua
  exibido, com o IC largo — o flag so marca que a leitura e fraca.
- hora = hora BRT do fecho do candle de expiracao (hora_brt da op,
  ou derivada do epoch com FUSO_BRT_S). As 24 horas sempre aparecem;
  hora sem operacao e balde 'sem_amostra'. Par esperado sem operacao
  tambem e balde 'sem_amostra'.

Deterministico: mesma entrada => mesma saida (chaves ordenadas, sem
relogio no relatorio). Resultado historico, NAO e garantia; nunca
entra no aprendizado.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

from analysis import candles as dl
from engine.backtest.backtest_m15 import (FUSO_BRT_S, candles_de_json,
                                          simula_par)
from engine.backtest.job import PARES_25
from engine.backtest.payout_map import PAYOUT_PADRAO
from engine.storage.medidor_estatistica import breakeven, wilson

SCHEMA_VERSION = 1
AMOSTRA_MINIMA = 30
STAKE_PADRAO = 1.0


def _hora_brt(op: dict):
    """Hora BRT (0-23) da op: hora_brt, ou derivada do epoch."""
    hora = op.get("hora_brt")
    if type(hora) is int and 0 <= hora <= 23:
        return hora
    epoch = op.get("epoch")
    if type(epoch) is int and epoch > 0:
        return int(((epoch + FUSO_BRT_S) % 86400) // 3600)
    try:
        epoch_i = int(epoch)
    except (TypeError, ValueError):
        return None
    if epoch_i <= 0:
        return None
    return int(((epoch_i + FUSO_BRT_S) % 86400) // 3600)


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
    except (TypeError, ValueError):
        return None
    if not math.isfinite(payout) or payout <= 1.0:
        return None
    hora = _hora_brt(op)
    if hora is None:
        return None
    pnl = op.get("pnl", 0.0)
    try:
        pnl_f = float(pnl)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(pnl_f):
        return None
    return {"symbol": symbol, "resultado": resultado, "payout": payout,
            "hora": hora, "pnl": pnl_f}


def novo_balde() -> dict:
    """Balde vazio (regra de balde compartilhada; ver cabecalho)."""
    return {"n": 0, "wins": 0, "losses": 0, "empates": 0,
            "profit_total": 0.0, "payout_soma": 0.0}


def soma_op(balde: dict, op: dict) -> None:
    """Soma uma op normalizada no balde (regra compartilhada)."""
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


def finaliza_balde(balde: dict) -> dict:
    """Balde -> metricas com IC de Wilson e conclusao por intervalo.

    Regra compartilhada (a fonte e este modulo, item 24); o walk-forward
    (item 25) importa daqui e o retreino (item 26) importa no follow-up.
    """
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


def cortes(ops: list, pares=None) -> dict:
    """Computa total + por payout/par/hora a partir das ops lidas."""
    total = novo_balde()
    por_payout: dict = {}
    por_par: dict = {}
    por_hora = {"%02d" % h: novo_balde() for h in range(24)}
    if pares:
        for s in pares:
            por_par.setdefault(s, novo_balde())
    ignoradas = 0
    for op in ops:
        norm = _valida_op(op)
        if norm is None:
            ignoradas += 1
            continue
        soma_op(total, norm)
        soma_op(por_payout.setdefault("%.2f" % norm["payout"], novo_balde()),
              norm)
        soma_op(por_par.setdefault(norm["symbol"], novo_balde()), norm)
        soma_op(por_hora["%02d" % norm["hora"]], norm)
    pares_sem_dados = sorted(
        s for s, b in por_par.items() if b["n"] == 0) if pares else []
    return {
        "schema_version": SCHEMA_VERSION,
        "total": finaliza_balde(total),
        "por_payout": {k: finaliza_balde(v)
                       for k, v in sorted(por_payout.items())},
        "por_par": {k: finaliza_balde(v) for k, v in sorted(por_par.items())},
        "por_hora": {k: finaliza_balde(v) for k, v in sorted(por_hora.items())},
        "ignoradas": ignoradas,
        "pares_sem_dados": pares_sem_dados,
        "notas": [
            "hora = hora BRT do fecho do candle de expiracao.",
            "breakeven = 1 / payout TOTAL medio do balde.",
            "IC = Wilson a 95%% (medidor_estatistica.wilson); n=0 => sem "
            "intervalo, nunca inventado.",
            "conclusao usa o intervalo: 'acima'/'abaixo' so com o IC "
            "inteiro de um lado do breakeven; 'inconclusivo' se cruzar.",
            "amostra_insuficiente: n < %d; o numero continua exibido." % (
                AMOSTRA_MINIMA),
            "empate de fecho = devolucao, fora da contagem de n.",
        ],
    }


def gerar_relatorio(diretorio_candles, pares=None, stake=STAKE_PADRAO,
                    payout=PAYOUT_PADRAO):
    """Roda o backtest offline e devolve o relatorio de acerto (dict)."""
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
    ops_por_par = {}
    for s in pares:
        ops_por_par[s] = simula_par(s, candles[s], payout=payout,
                                    stake=stake)
    todas = [o for v in ops_por_par.values() for o in v]
    rel = cortes(todas, pares=pares)
    epochs = [c.epoch for v in candles.values() for c in v]
    primeiro = min(epochs)
    ultimo = max(epochs)

    def _iso(epoch):
        return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC")

    rel["payout"] = payout
    rel["payout_convencao"] = "TOTAL"
    rel["stake"] = stake
    rel["fonte"] = ("candles M15 baixados da Deriv publica "
                    "(wss api.derivws.com) + backtest deterministico do "
                    "motor; janela em 'janela'")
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

    cab = ("| corte | n | wins | acerto | breakeven | IC 95% Wilson "
           "| conclusao | amostra_insuficiente |")
    sep = "|---|---:|---:|---:|---:|---:|---|---:|"
    out = ["# Acerto vs breakeven por payout, par e hora (item 24)", ""]
    if "janela" in rel:
        out += ["janela: %s a %s" % (rel["janela"]["primeiro"],
                                     rel["janela"]["ultimo"]),
                "payout TOTAL %.2f, stake %.2f" % (rel["payout"],
                                                   rel["stake"]),
                ""]
    out += ["## Total", "", cab, sep, _linha("TOTAL", rel["total"]), "",
            "## Por payout", "", cab, sep]
    out += [_linha(k, b) for k, b in rel["por_payout"].items()]
    out += ["", "## Por par", "", cab, sep]
    out += [_linha(k, b) for k, b in rel["por_par"].items()]
    out += ["", "## Por hora (BRT)", "", cab, sep]
    out += [_linha(k, b) for k, b in rel["por_hora"].items()]
    out += ["", "## Notas", ""]
    out += ["- " + nota for nota in rel["notas"]]
    if rel["pares_sem_dados"]:
        out.append("- sem dados suficientes: "
                   + ", ".join(rel["pares_sem_dados"]))
    if rel["ignoradas"]:
        out.append("- ops ignoradas (invalidas): %d" % rel["ignoradas"])
    out.append("")
    return "\n".join(out)


def main(argv=None) -> int:
    """CLI: python3 analysis/acerto_breakeven.py --candles DIR --saida DIR.

    Escreve relatorio.json + relatorio.md em --saida. Saida 0 = ok,
    1 = erro de dados, 2 = argumentos invalidos.
    """
    parser = argparse.ArgumentParser(
        description="Relatorio acerto vs breakeven por payout/par/hora "
                    "(item 24).")
    parser.add_argument("--candles", required=True,
                        help="diretorio com <symbol>.json (analysis/dados/)")
    parser.add_argument("--saida", default="./acerto-breakeven-relatorio",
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
            print("acerto_breakeven: erro: par desconhecido "
                  "(use PARES_25 do motor)", file=sys.stderr)
            return 2
    if args.stake <= 0 or args.payout <= 1.0:
        print("acerto_breakeven: erro: --stake positiva e --payout > 1.0",
              file=sys.stderr)
        return 2
    try:
        rel = gerar_relatorio(args.candles, pares=pares,
                              stake=args.stake, payout=args.payout)
    except (ValueError, OSError) as exc:
        print("acerto_breakeven: erro: %s" % exc, file=sys.stderr)
        return 1
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / "relatorio.json").write_text(
        json.dumps(rel, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8")
    (saida / "relatorio.md").write_text(relatorio_markdown(rel),
                                        encoding="utf-8")
    t = rel["total"]
    print("acerto_breakeven: %d ops (%d wins, acerto %s, breakeven %s, "
          "conclusao %s) em %s"
          % (t["n"], t["wins"],
             ("%.4f" % t["acerto"]) if t["acerto"] is not None else "-",
             ("%.4f" % t["breakeven"]) if t["breakeven"] is not None else "-",
             t["conclusao"], saida))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
