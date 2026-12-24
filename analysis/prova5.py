"""Classificador da prova do item 5 (24h de dia util) - analise pura.

Leitura apenas: nao toca em motor, ordem, stake, sentinela nem rede.
So stdlib. Reusa as bordas M15 e a classificacao base do item 29
(analysis/prova29.py) e adiciona o que o item 5 exige e o item 29 nao
tinha: gap explicado por noticia High auditavel ou pausa registrada,
bloqueio fora de noticia High e o gate de noticia separado do veredito
das 24h.

Criterio (item 5): 24h continuas de dia util pos-instalacao, bordas
rodando, todo gap explicado (mercado fechado, noticia High auditavel
ou pausa registrada) e nenhum bloqueio fora de noticia High. Sem
noticia High na janela, o gate fica NAO_OBSERVADO: nao reprova as 24h
e nao conta como gate provado.

Entradas de analisa_janela (tudo epoch em segundos):
- bordas: {epoch_da_borda: [status finais das tentativas]}. Status
  terminal ok: settled/no_signal_documented; mercado fechado:
  market_closed (mesmos do item 29).
- eventos_high: [{fonte, evento, epoch}] pre-registrados. Evento sem
  fonte, sem nome ou sem epoch inteiro NAO e auditavel e nao explica
  gap nenhum (fail-closed); entra em eventos_high_invalidos.
- pausas: [{inicio, fim, motivo}] registradas. Pausa sem motivo ou
  com fim <= inicio nao explica gap (fail-closed).
- bloqueios: [{epoch, reason_code}] de bloqueio de operacao/ciclo.
  Bloqueio so e "dentro de noticia High" se o reason_code for de
  noticia E houver evento High auditavel dentro do blackout
  (+-BLACKOUT_MIN, mesma janela do motor). Qualquer outro bloqueio e
  fora de noticia High e reprova.

Vereditos separados, sem inflar:
- item5: PASS ou FAIL (24h continuas com gaps explicados).
- gate_noticia_high: PROVADO (houve High e bloqueio registrado so
  dentro do blackout dela), NAO_PROVADO (bloqueio fora de High) ou
  NAO_OBSERVADO (sem High na janela, ou High sem bloqueio registrado).
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone

from analysis import prova29

DURACAO_MIN_S = 24 * 3600
BLACKOUT_MIN = 15
REASON_NOTICIA = (
    "high_impact_news",
    "tokei_blocked",
    "tokei_blocked_after_analysis",
    "news_blackout",
)
STATUS_BLOQUEIO_NOTICIA = REASON_NOTICIA
CLASSES = ("ok", "mercado_fechado", "noticia_high", "pausa_registrada",
           "bloqueado_manual_review", "perdida", "incompleto",
           "pendente")


def _iso_brt(epoch):
    fuso = timezone(timedelta(hours=-3))
    return datetime.fromtimestamp(int(epoch), tz=fuso).strftime(
        "%Y-%m-%dT%H:%M:%S-03:00")


def eventos_auditaveis(eventos_high, inicio, fim):
    """Separa eventos High auditaveis (na janela) dos invalidos.

    Auditavel = dict com fonte e evento (str nao vazia) e epoch int
    dentro de [inicio, fim]. Fora da janela nao explica gap da janela.
    """
    validos = []
    invalidos = []
    for ev in eventos_high or ():
        if (type(ev) is dict
                and type(ev.get("fonte")) is str and ev["fonte"].strip()
                and type(ev.get("evento")) is str and ev["evento"].strip()
                and type(ev.get("epoch")) is int
                and inicio <= ev["epoch"] <= fim):
            validos.append({"fonte": ev["fonte"].strip(),
                            "evento": ev["evento"].strip(),
                            "epoch": ev["epoch"]})
        else:
            invalidos.append(ev)
    validos.sort(key=lambda e: e["epoch"])
    return validos, invalidos


def pausas_validas(pausas):
    """Pausas registradas validas: motivo nao vazio e fim > inicio."""
    validas = []
    invalidas = []
    for pausa in pausas or ():
        if (type(pausa) is dict
                and type(pausa.get("inicio")) is int
                and type(pausa.get("fim")) is int
                and pausa["fim"] > pausa["inicio"]
                and type(pausa.get("motivo")) is str
                and pausa["motivo"].strip()):
            validas.append({"inicio": pausa["inicio"],
                            "fim": pausa["fim"],
                            "motivo": pausa["motivo"].strip()})
        else:
            invalidas.append(pausa)
    validas.sort(key=lambda p: p["inicio"])
    return validas, invalidas


def _evento_no_blackout(epoch, eventos, blackout_s):
    for ev in eventos:
        if abs(ev["epoch"] - epoch) <= blackout_s:
            return ev
    return None


def _pausa_cobre(epoch, pausas):
    for pausa in pausas:
        if pausa["inicio"] <= epoch <= pausa["fim"]:
            return pausa
    return None


def classifica_borda_item5(borda, status_list, finalize_ts, *,
                           eventos=(), pausas=(),
                           blackout_min=BLACKOUT_MIN):
    """Classe de uma borda esperada no criterio do item 5.

    Ordem fail-closed: terminal ok e mercado fechado vem do registro;
    depois pausa registrada; depois noticia High auditavel (status de
    bloqueio de noticia ou borda ausente dentro do blackout de evento
    auditavel); o resto cai na classificacao base do item 29
    (bloqueado_manual_review/perdida/incompleto/pendente).
    """
    base = prova29.classifica_borda(borda, status_list, finalize_ts)
    if base in ("ok", "mercado_fechado"):
        return base
    if _pausa_cobre(borda, pausas) is not None:
        return "pausa_registrada"
    blackout_s = int(blackout_min) * 60
    if _evento_no_blackout(borda, eventos, blackout_s) is not None:
        if (not status_list
                or any(s in STATUS_BLOQUEIO_NOTICIA
                       for s in status_list)):
            return "noticia_high"
    return base


def classifica_bloqueios(bloqueios, eventos, *,
                         blackout_min=BLACKOUT_MIN):
    """Bloqueios dentro/fora de noticia High auditavel.

    Dentro exige reason_code de noticia E evento auditavel no
    blackout. Sem reason_code, com reason de outra causa ou sem
    evento auditavel: fora (fail-closed).
    """
    blackout_s = int(blackout_min) * 60
    dentro = []
    fora = []
    for bloqueio in bloqueios or ():
        epoch = bloqueio.get("epoch") if type(bloqueio) is dict else None
        reason = (bloqueio.get("reason_code")
                  if type(bloqueio) is dict else None)
        evento = (_evento_no_blackout(epoch, eventos, blackout_s)
                  if type(epoch) is int else None)
        registro = {"epoch": epoch, "reason_code": reason,
                    "evento": evento["evento"] if evento else None,
                    "fonte": evento["fonte"] if evento else None}
        if reason in REASON_NOTICIA and evento is not None:
            dentro.append(registro)
        else:
            fora.append(registro)
    return dentro, fora


def analisa_janela(inicio, fim, bordas=None, *, eventos_high=(),
                   pausas=(), bloqueios=(), finalize_ts=None,
                   blackout_min=BLACKOUT_MIN):
    """Analisa a janela do item 5. Devolve relatorio dict (so leitura).

    bordas: {epoch: [status]}; chaves str (JSON) sao aceitas e
    convertidas para int. finalize_ts default = fim.
    """
    inicio = int(inicio)
    fim = int(fim)
    if finalize_ts is None:
        finalize_ts = fim
    por_borda = {}
    for chave, status_list in (bordas or {}).items():
        try:
            epoch = int(chave)
        except (TypeError, ValueError):
            continue
        if type(status_list) is list:
            por_borda[epoch] = [s for s in status_list
                                if type(s) is str]
        elif type(status_list) is str:
            por_borda[epoch] = [status_list]
    eventos, eventos_invalidos = eventos_auditaveis(
        eventos_high, inicio, fim)
    pausas_ok, pausas_invalidas = pausas_validas(pausas)
    dentro, fora = classifica_bloqueios(
        bloqueios, eventos, blackout_min=blackout_min)

    esperadas = prova29.bordas_esperadas(inicio, fim)
    contagem = {classe: 0 for classe in CLASSES}
    detalhe = []
    for borda in esperadas:
        status_list = por_borda.get(borda, [])
        classe = classifica_borda_item5(
            borda, status_list, finalize_ts, eventos=eventos,
            pausas=pausas_ok, blackout_min=blackout_min)
        contagem[classe] += 1
        detalhe.append({"borda": borda, "borda_brt": _iso_brt(borda),
                        "status": status_list,
                        "classificacao": classe})
    gaps = [d for d in detalhe if d["classificacao"] != "ok"]
    nao_explicados = [d for d in detalhe if d["classificacao"] in
                      ("perdida", "incompleto", "pendente",
                       "bloqueado_manual_review")]

    motivos = []
    if fim - inicio < DURACAO_MIN_S:
        motivos.append("janela menor que 24h: %ds" % (fim - inicio))
    if not esperadas:
        motivos.append("janela sem bordas M15 esperadas")
    if contagem["ok"] == 0:
        motivos.append("nenhuma borda ok na janela")
    if nao_explicados:
        motivos.append(
            "%d borda(s) sem explicacao valida (perdida/incompleta/"
            "pendente/bloqueio manual): %s"
            % (len(nao_explicados),
               [d["borda_brt"] for d in nao_explicados]))
    if fora:
        motivos.append(
            "%d bloqueio(s) fora de noticia High auditavel: %s"
            % (len(fora),
               [{"epoch": b["epoch"], "reason_code": b["reason_code"]}
                for b in fora]))

    if fora:
        gate = "NAO_PROVADO"
    elif eventos and (dentro or contagem["noticia_high"] > 0):
        gate = "PROVADO"
    else:
        gate = "NAO_OBSERVADO"

    return {
        "janela": {"inicio_epoch": inicio, "fim_epoch": fim,
                   "inicio_brt": _iso_brt(inicio),
                   "fim_brt": _iso_brt(fim),
                   "duracao_s": fim - inicio},
        "bordas": {"esperadas": len(esperadas), "contagem": contagem,
                   "detalhe": detalhe, "gaps": gaps,
                   "nao_explicados": nao_explicados},
        "eventos_high_auditaveis": eventos,
        "eventos_high_invalidos": len(eventos_invalidos),
        "pausas_registradas": pausas_ok,
        "pausas_invalidas": len(pausas_invalidas),
        "pausa_total_s": sum(p["fim"] - p["inicio"] for p in pausas_ok),
        "bloqueios_dentro_high": dentro,
        "bloqueios_fora_high": fora,
        "blackout_min": int(blackout_min),
        "veredito_item5": "PASS" if not motivos else "FAIL",
        "gate_noticia_high": gate,
        "motivos_fail": motivos,
    }


def relatorio_markdown(rel):
    """Renderiza o relatorio (dict) como Markdown sanitizado."""
    janela = rel["janela"]
    linhas = ["# Prova do item 5 (24h) - relatorio do classificador", ""]
    linhas.append("Janela: %s ate %s (BRT); duracao %.1f h." % (
        janela["inicio_brt"], janela["fim_brt"],
        janela["duracao_s"] / 3600.0))
    linhas.append("")
    linhas.append("## Veredito item 5: %s" % rel["veredito_item5"])
    linhas.append("## Gate noticia High: %s" % rel["gate_noticia_high"])
    linhas.append("")
    if rel["motivos_fail"]:
        linhas.append("Motivos do FAIL:")
        for motivo in rel["motivos_fail"]:
            linhas.append("- %s" % motivo)
        linhas.append("")
    contagem = rel["bordas"]["contagem"]
    linhas.append("## Bordas")
    linhas.append("")
    linhas.append("Esperadas: %d; %s." % (
        rel["bordas"]["esperadas"],
        "; ".join("%s: %d" % (classe, contagem[classe])
                  for classe in CLASSES)))
    linhas.append("")
    if rel["bordas"]["gaps"]:
        linhas.append("Gaps por borda:")
        for gap in rel["bordas"]["gaps"]:
            linhas.append("- %s: %s (status %s)" % (
                gap["borda_brt"], gap["classificacao"],
                gap["status"] or "ausente"))
        linhas.append("")
    linhas.append("## Noticia High e bloqueios")
    linhas.append("")
    linhas.append("Eventos High auditaveis na janela: %d "
                  "(invalidos/fora: %d); blackout +-%d min." % (
                      len(rel["eventos_high_auditaveis"]),
                      rel["eventos_high_invalidos"],
                      rel["blackout_min"]))
    for ev in rel["eventos_high_auditaveis"]:
        linhas.append("- %s: %s (%s)" % (
            _iso_brt(ev["epoch"]), ev["evento"], ev["fonte"]))
    linhas.append("Bloqueios dentro de High: %d; fora de High: %d." % (
        len(rel["bloqueios_dentro_high"]),
        len(rel["bloqueios_fora_high"])))
    linhas.append("Pausas registradas: %d (total %d s; invalidas: %d)."
                  % (len(rel["pausas_registradas"]),
                     rel["pausa_total_s"], rel["pausas_invalidas"]))
    linhas.append("")
    return "\n".join(linhas)


def main(argv=None):
    """CLI: le JSON de entrada e imprime o relatorio Markdown.

    Entrada: {"inicio": epoch, "fim": epoch,
              "bordas": {"<epoch>": ["settled", ...]},
              "eventos_high": [{"fonte": ..., "evento": ...,
                                "epoch": ...}],
              "pausas": [{"inicio": ..., "fim": ..., "motivo": ...}],
              "bloqueios": [{"epoch": ..., "reason_code": ...}]}
    Saida 0 se item5 PASS, 1 se FAIL, 2 se entrada ilegivel.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print("uso: python -m analysis.prova5 entrada.json",
              file=sys.stderr)
        return 2
    try:
        with open(argv[0], encoding="utf-8") as arq:
            entrada = json.load(arq)
        rel = analisa_janela(
            entrada["inicio"], entrada["fim"],
            entrada.get("bordas") or {},
            eventos_high=entrada.get("eventos_high") or (),
            pausas=entrada.get("pausas") or (),
            bloqueios=entrada.get("bloqueios") or ())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("entrada ilegivel: %s" % type(exc).__name__,
              file=sys.stderr)
        return 2
    print(relatorio_markdown(rel))
    return 0 if rel["veredito_item5"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
