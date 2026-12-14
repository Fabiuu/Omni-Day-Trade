"""Retreino cronologico offline por blocos, versionado (item 26).

Recalcula as estatisticas (acerto por par/hora) e os pesos por par em
blocos cronologicos (meses corridos, UTC), usando SO os dados ate o fim
de cada bloco — nada do futuro. Cada bloco gera uma VERSAO (v1, v2, ...)
com o estado retreinado acumulado ate ali, e o relatorio registra como
os pesos evoluem de versao em versao. Offline, so leitura e calculo:
nenhum peso sai daqui para o motor, nenhum arquivo do motor e tocado,
nenhum flag e ligado.

    python3 analysis/retreino_cronologico.py --candles <dir> --saida <dir>
        [--pares frxEURUSD,...] [--stake 1.0] [--payout 1.75]

Escreve `relatorio.json` + `relatorio.md` em `--saida`. Saida 0 = ok,
1 = erro de dados, 2 = argumentos invalidos.

PESO POR PAR (regra offline, documentada; NAO e a regra do motor):
o motor aplica o multiplicador do scorecard por AGENTE (votos, com
t-stat da serie de retorno das decisoes do agente). Aqui nao ha votos
de agentes offline (so candles + backtest deterministico), entao o
mesmo multiplicador e aplicado por PAR, sobre a serie de retorno das
ops do backtest daquele par. A formula e a mesma, a unidade e outra:
- retorno por op liquidada: win => +taxa (payout TOTAL - 1, via
  `taxa_de_total`); loss => -1,0. Mesma conta de `return_of` do
  scorecard.
- t_stat = media / desvio * sqrt(n), com `statistics.mean`/`stdev`
  (mesma conta de `score_decisions`); n < 2 ou desvio 0 => None.
- mult = `multiplier(t_stat, n)` do motor (REUSADO por import, nunca
  reimplementado; MIN_EVIDENCE=20, SLOPE=0,25, FLOOR=0,25, CAP=2,0).
- peso = clamp(mult, 0,5, 2,0), mesma faixa do motor
  (`peso_scorecard.PESO_MIN/PESO_MAX`, REUSADOS).
Sem evidencia (n < 20 ou t_stat None) o peso fica 1,0 (neutro, igual
ao motor). O peso e so observacao versionada; nunca entra no motor.

BARREIRA ANTI-VAZAMENTO (explicita; e o ponto do item):
1. O retreino usa a corrida unica do backtest (causal: o sinal so usa
   candles passados), filtrada por epoch — nunca re-roda por janela,
   entao nao ha artefato de aquecimento (diferente do item 25, que
   re-aquece 250 velas por janela).
2. A versao do bloco k usa SO ops com epoch < fim do bloco (passado
   estrito). Nenhuma op e contada em duas versoes como "nova": cada
   versao e o acumulado ate ali; o "bloco" da versao sao as ops com
   epoch em [inicio, fim).
3. Nenhum parametro e ajustado em lugar nenhum: o simula_par e fixo.
   O acumulado e referencia, nunca calibracao — nada do bloco volta
   para o acumulado anterior.
4. Versoes ordenadas e distintas: cada versao tem id unico (v1, v2,
   ...) e "ate" estritamente crescente; o peso da versao k so depende
   das versoes <= k.

Regra de balde (identica a do item 24, `analysis/acerto_breakeven.py`,
cujo modulo vive na PR #315 ainda nao mergeada — por isso a conta e
duplicada aqui em vez de importada; breakeven e Wilson sao REUSADOS
de `engine.storage.medidor_estatistica`, ponto unico de
normalizacao): breakeven = 1 / payout TOTAL medio do balde; IC de
Wilson a 95%; conclusao usa o INTERVALO ('acima'/'abaixo' so com o
IC inteiro de um lado do breakeven; 'inconclusivo' se cruzar;
'sem_amostra' se n == 0); amostra_insuficiente: n < AMOSTRA_MINIMA
(30). Empate de fecho = devolucao, fora da contagem de n.
`janelas_mensais` e duplicada de `analysis/walk_forward.py` (PR #317
ainda nao mergeada) pelo mesmo motivo; a consolidacao das duas
duplicacoes vem depois do merge da #315/#317.

Deterministico: mesma entrada => mesma saida (chaves ordenadas, sem
relogio no relatorio). Resultado historico, NAO e garantia; nunca
entra no aprendizado.
"""
from __future__ import annotations

import argparse
import calendar
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, stdev

from analysis import candles as dl
from engine.agents.evidence_scorecard import multiplier
from engine.backtest.backtest_m15 import (DURACAO_S, FUSO_BRT_S,
                                          candles_de_json, simula_par)
from engine.backtest.job import PARES_25
from engine.backtest.payout_map import PAYOUT_PADRAO
from engine.data.peso_scorecard import PESO_MAX, PESO_MIN
from engine.storage.medidor_estatistica import (breakeven, taxa_de_total,
                                                wilson)

SCHEMA_VERSION = 1
AMOSTRA_MINIMA = 30
STAKE_PADRAO = 1.0


def janelas_mensais(primeiro: int, ultimo: int) -> list:
    """Meses corridos (UTC) cobrindo [primeiro, ultimo), sem buraco.

    Duplicada de `analysis/walk_forward.py` (PR #317 nao mergeada);
    consolidar depois do merge. Cada janela: {'rotulo': 'YYYY-MM',
    'inicio', 'fim', 'parcial'}. `primeiro` precisa ser < `ultimo`
    (senao ValueError).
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
    """Op normalizada ou None (ignorada, fail-closed).

    Aceita o formato cru do simula_par ("result") e o ja normalizado
    ("resultado"): normalizar duas vezes devolve o equivalente, sem
    perder nada (o _peso revalida o balde, que ja e normalizado).
    """
    if type(op) is not dict:
        return None
    symbol = op.get("symbol")
    resultado = op.get("result")
    if resultado is None:
        resultado = op.get("resultado")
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
    hora = _hora_brt(op)
    if hora is None:
        return None
    return {"symbol": symbol, "resultado": resultado, "payout": payout,
            "pnl": pnl, "epoch": epoch, "hora": hora}


def _balde() -> dict:
    return {"n": 0, "wins": 0, "losses": 0, "empates": 0,
            "profit_total": 0.0, "payout_soma": 0.0, "ops": []}


def _soma(balde: dict, op: dict) -> None:
    balde["ops"].append(op)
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


def _t_stat(retornos: list) -> float | None:
    """t-stat da serie de retorno (mesma conta do scorecard).

    media / desvio * sqrt(n); n < 2 ou desvio 0 => None (sem sinal).
    """
    n = len(retornos)
    if n < 2:
        return None
    sd = stdev(retornos)
    if sd <= 0:
        return None
    return mean(retornos) / sd * math.sqrt(n)


def _peso(ops: list) -> dict:
    """Peso do conjunto de ops: t-stat + multiplicador do motor.

    Retornos: win => +taxa (payout TOTAL - 1); loss => -1,0 (mesma
    conta de `return_of`). Empate nao entra (sem retorno). Peso =
    clamp(multiplier(t_stat, n), PESO_MIN, PESO_MAX); sem evidencia
    (n < MIN_EVIDENCE do motor ou t_stat None) o peso fica 1,0.
    Ops sao normalizadas aqui (aceita o formato cru do simula_par).
    """
    liq = []
    for op in ops:
        norm = _valida_op(op)
        if norm is not None and norm["resultado"] in ("win", "loss"):
            liq.append(norm)
    n = len(liq)
    retornos = [taxa_de_total(o["payout"]) if o["resultado"] == "win"
                else -1.0 for o in liq]
    t_stat = _t_stat(retornos)
    mult = multiplier(t_stat, n)
    peso = min(PESO_MAX, max(PESO_MIN, mult))
    return {"n": n, "t_stat": t_stat, "multiplier": mult, "peso": peso}


def _finaliza(balde: dict) -> dict:
    """Balde -> metricas com IC de Wilson, conclusao e peso."""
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
    peso = _peso(balde["ops"])
    return {"n": n, "wins": wins, "losses": balde["losses"],
            "empates": balde["empates"],
            "profit_total": round(balde["profit_total"], 6),
            "acerto": acerto, "breakeven": be,
            "ic_inf": lo, "ic_sup": hi,
            "acima_breakeven": acima, "conclusao": conclusao,
            "amostra_insuficiente": n < AMOSTRA_MINIMA,
            "t_stat": peso["t_stat"], "multiplier": peso["multiplier"],
            "peso": peso["peso"]}


def _agrega(ops: list, pares: list) -> dict:
    """Agrega ops em total + por par + por hora numa so passada.

    Evita o filtro quadratico (uma passada por par/hora por versao):
    cada op entra uma vez no total, uma no par e uma na hora.
    """
    total = _balde()
    por_par = {s: _balde() for s in pares}
    por_hora = {"%02d" % h: _balde() for h in range(24)}
    ignoradas = 0
    for op in ops:
        norm = _valida_op(op)
        if norm is None:
            ignoradas += 1
            continue
        _soma(total, norm)
        _soma(por_par.setdefault(norm["symbol"], _balde()), norm)
        _soma(por_hora["%02d" % norm["hora"]], norm)
    return {"total": _finaliza(total),
            "por_par": {k: _finaliza(v)
                        for k, v in sorted(por_par.items())},
            "por_hora": {k: _finaliza(v)
                         for k, v in sorted(por_hora.items())},
            "ignoradas": ignoradas}


def _finaliza_ops(ops: list) -> dict:
    """Total + ignoradas de uma lista de ops (formato do simula_par)."""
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


def retreino(candles_por_par, *, simula=simula_par,
             payout=PAYOUT_PADRAO, stake=STAKE_PADRAO) -> dict:
    """Retreino cronologico mensal: uma versao por bloco, acumulada.

    A corrida unica do backtest e causal (sinal so usa passado), entao
    filtrar as ops por epoch nao vaza futuro: a versao do bloco k usa
    SO ops com epoch < fim do bloco. Cada versao traz o acumulado (o
    estado retreinado) e o bloco (as ops novas do mes), por par e por
    hora, com o peso e a evolucao vs a versao anterior.
    """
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
    # Corrida unica de referencia (igual aos itens 24/25): causal, por
    # isso filtrar por epoch nao vaza futuro e nao precisa de
    # re-aquecimento por bloco (diferente do item 25).
    ops_totais = []
    for s in pares:
        ops_totais.extend(simula(s, sorted(candles_por_par[s],
                                           key=lambda c: c.epoch),
                                 payout=payout, stake=stake))
    ops_totais.sort(key=lambda o: o.get("epoch", 0))
    versoes = []
    anterior = None
    for k, j in enumerate(janelas_mensais(primeiro, ultimo), start=1):
        inicio, fim = j["inicio"], j["fim"]
        acum_ops = [o for o in ops_totais if o.get("epoch", -1) < fim]
        bloco_ops = [o for o in ops_totais
                     if inicio <= o.get("epoch", -1) < fim]
        acum = _agrega(acum_ops, pares)
        bloco = _agrega(bloco_ops, pares)
        acum_par = acum["por_par"]
        bloco_par = bloco["por_par"]
        acum_hora = acum["por_hora"]
        bloco_hora = bloco["por_hora"]
        evolucao = {}
        for s in pares:
            peso = acum_par[s]["peso"]
            acerto = acum_par[s]["acerto"]
            if anterior is None:
                evolucao[s] = {"peso": peso, "delta_peso": None,
                               "acerto": acerto, "delta_acerto": None}
            else:
                peso_ant = anterior["acumulado"]["por_par"][s]["peso"]
                acerto_ant = anterior["acumulado"]["por_par"][s]["acerto"]
                evolucao[s] = {
                    "peso": peso,
                    "delta_peso": (None if peso is None or peso_ant is None
                                   else peso - peso_ant),
                    "acerto": acerto,
                    "delta_acerto": (None if acerto is None
                                     or acerto_ant is None
                                     else acerto - acerto_ant)}
        versao = {"versao": "v%d" % k, "rotulo": j["rotulo"],
                  "inicio": inicio, "fim": fim, "parcial": j["parcial"],
                  "ate_epoch": fim,
                  "ate": datetime.fromtimestamp(
                      fim, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                  "acumulado": {"total": acum["total"],
                                "por_par": acum_par,
                                "por_hora": acum_hora,
                                "ignoradas": acum["ignoradas"]},
                  "bloco": {"total": bloco["total"],
                            "por_par": bloco_par,
                            "por_hora": bloco_hora,
                            "ignoradas": bloco["ignoradas"]},
                  "evolucao_pesos": evolucao}
        versoes.append(versao)
        anterior = versao
    # Resumo da evolucao por par: peso inicial/final/min/max.
    resumo_pares = {}
    for s in pares:
        pesos = [v["acumulado"]["por_par"][s]["peso"] for v in versoes]
        acertos = [v["acumulado"]["por_par"][s]["acerto"] for v in versoes]
        acertos_validos = [a for a in acertos if a is not None]
        resumo_pares[s] = {
            "peso_primeiro": pesos[0] if pesos else None,
            "peso_ultimo": pesos[-1] if pesos else None,
            "peso_min": min(pesos) if pesos else None,
            "peso_max": max(pesos) if pesos else None,
            "delta_total": (None if len(pesos) < 2 else
                            pesos[-1] - pesos[0]),
            "acerto_primeiro": acertos_validos[0] if acertos_validos
            else None,
            "acerto_ultimo": acertos_validos[-1] if acertos_validos
            else None}
    total_final = versoes[-1]["acumulado"]["total"] if versoes else None
    # Corrida unica (todas as ops, sem filtro de epoch) e as ops fora
    # das versoes: as que expiram exatamente no limite da janela
    # (epoch >= fim da ultima versao). O corte [inicio, fim) as deixa
    # fora — documentado aqui, nunca escondido. O total da corrida
    # unica tem que bater com o do item 24 nos mesmos candles.
    total_unica = _finaliza_ops(ops_totais)
    excluidas = {"n": total_unica["n"] - total_final["n"],
                 "wins": total_unica["wins"] - total_final["wins"],
                 "nota": ("ops com epoch >= fim da ultima versao "
                          "(expiram no limite da janela); fora das "
                          "versoes pelo corte [inicio, fim), nunca por "
                          "erro")}
    return {
        "schema_version": SCHEMA_VERSION,
        "versoes": versoes,
        "resumo_pesos_por_par": resumo_pares,
        "total_final": total_final,
        "total_corrida_unica": total_unica,
        "ops_excluidas_limite": excluidas,
        "pares_sem_dados": sorted(
            s for s in pares
            if not [o for o in ops_totais if o.get("symbol") == s]),
        "notas": [
            "uma versao por mes corrido (UTC); a versao do bloco k usa "
            "SO ops com epoch < fim do bloco (passado estrito).",
            "peso por par = multiplicador do scorecard do motor "
            "(evidence_scorecard.multiplier, REUSADO) sobre o t-stat "
            "da serie de retorno do par; clamp [0,5; 2,0] igual ao do "
            "motor (peso_scorecard.PESO_MIN/PESO_MAX).",
            "o motor aplica o multiplicador por AGENTE (votos); aqui "
            "aplica-se por PAR (acertos do backtest) porque nao ha "
            "votos de agentes offline. A formula e a mesma, a unidade "
            "e outra; o peso e so observacao versionada, nunca entra "
            "no motor.",
            "sem evidencia (n < 20 do motor ou t_stat None) o peso "
            "fica 1,0 (neutro, igual ao motor).",
            "breakeven = 1 / payout TOTAL medio do balde; IC = Wilson a "
            "95%% (medidor_estatistica.wilson).",
            "conclusao usa o intervalo: 'acima'/'abaixo' so com o IC "
            "inteiro de um lado do breakeven; 'inconclusivo' se cruzar.",
            "amostra_insuficiente: n < %d; o numero continua exibido." % (
                AMOSTRA_MINIMA),
            "o total da corrida unica pode superar o total final por "
            "poucas ops: as que expiram exatamente no limite da janela "
            "(epoch >= fim da ultima versao) ficam fora das versoes "
            "pelo corte [inicio, fim); contadas em "
            "'ops_excluidas_limite', nunca escondidas.",
            "empate de fecho = devolucao, fora da contagem de n.",
        ],
    }


def gerar_relatorio(diretorio_candles, pares=None, stake=STAKE_PADRAO,
                    payout=PAYOUT_PADRAO):
    """Roda o retreino offline e devolve o relatorio (dict)."""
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
    rel = retreino(candles, payout=payout, stake=stake)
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
                    "motor, uma corrida unica filtrada por bloco; janela "
                    "em 'janela'")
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
        return ("| %s | %d | %d | %s | %s | %s | %s | %s | %.4f |" % (
            nome, b["n"], b["wins"], _num(b["acerto"]),
            _num(b["breakeven"]), _ic(b), b["conclusao"],
            "sim" if b["amostra_insuficiente"] else "nao", b["peso"]))

    cab = ("| corte | n | wins | acerto | breakeven | IC 95% Wilson "
           "| conclusao | amostra_insuficiente | peso |")
    sep = "|---|---:|---:|---:|---:|---:|---|---:|---:|"
    out = ["# Retreino cronologico offline por blocos (item 26)", ""]
    if "janela" in rel:
        out += ["janela: %s a %s" % (rel["janela"]["primeiro"],
                                     rel["janela"]["ultimo"]),
                "payout TOTAL %.2f, stake %.2f" % (rel["payout"],
                                                   rel["stake"]),
                ""]
    out += ["## Versoes (acumulado ate o fim do bloco)", "", cab, sep]
    for v in rel["versoes"]:
        t = v["acumulado"]["total"]
        out.append(_linha("%s%s (ate %s)" % (
            v["versao"], " parcial" if v["parcial"] else "", v["ate"]), t))
    out += ["", "## Totais", "", cab, sep,
            _linha("TOTAL final (ultima versao, acumulado)",
                   rel["total_final"]),
            _linha("TOTAL corrida unica (referencia, sem corte)",
                   rel["total_corrida_unica"]), ""]
    exc = rel["ops_excluidas_limite"]
    out.append("ops excluidas no limite (expiram no fim da janela): "
               "n=%d, wins=%d" % (exc["n"], exc["wins"]))
    out += ["", "## Evolucao do peso por par (acumulado)", "",
            "| par | peso v1 | peso final | min | max | delta total |",
            "|---|---:|---:|---:|---:|---:|"]
    for s, r in sorted(rel["resumo_pesos_por_par"].items()):
        out.append("| %s | %s | %s | %s | %s | %s |" % (
            s, _num(r["peso_primeiro"]), _num(r["peso_ultimo"]),
            _num(r["peso_min"]), _num(r["peso_max"]),
            _num(r["delta_total"])))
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
    """CLI: python3 analysis/retreino_cronologico.py --candles DIR --saida DIR.

    Escreve relatorio.json + relatorio.md em --saida. Saida 0 = ok,
    1 = erro de dados, 2 = argumentos invalidos.
    """
    parser = argparse.ArgumentParser(
        description="Retreino cronologico offline por blocos (item 26).")
    parser.add_argument("--candles", required=True,
                        help="diretorio com <symbol>.json (analysis/dados/)")
    parser.add_argument("--saida", default="./retreino-cronologico-relatorio",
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
            print("retreino_cronologico: erro: par desconhecido "
                  "(use PARES_25 do motor)", file=sys.stderr)
            return 2
    if args.stake <= 0:
        print("retreino_cronologico: erro: --stake precisa ser positiva",
              file=sys.stderr)
        return 2
    if args.payout <= 1.0:
        print("retreino_cronologico: erro: --payout precisa ser > 1.0",
              file=sys.stderr)
        return 2
    try:
        rel = gerar_relatorio(args.candles, pares=pares, stake=args.stake,
                              payout=args.payout)
    except (ValueError, OSError) as exc:
        print("retreino_cronologico: erro: %s" % exc, file=sys.stderr)
        return 1
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / "relatorio.json").write_text(
        json.dumps(rel, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8")
    (saida / "relatorio.md").write_text(relatorio_markdown(rel),
                                        encoding="utf-8")
    t = rel["total_final"]
    print("retreino_cronologico: %d versoes, total final n=%d (acerto %s, "
          "breakeven %s, conclusao %s) em %s"
          % (len(rel["versoes"]), t["n"],
             ("%.4f" % t["acerto"]) if t["acerto"] is not None else "-",
             ("%.4f" % t["breakeven"]) if t["breakeven"] is not None else "-",
             t["conclusao"], saida))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
