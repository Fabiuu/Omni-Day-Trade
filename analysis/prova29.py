"""Harness de medicao da prova do item 29 (24/7) - analise pura.

Leitura apenas: nunca escreve no work_root do motor, nunca toca em
ordem, stake ou sentinela. So stdlib; sem rede, sem motor.

Criterios da prova (decisao registrada 06/12, substitui o soak fixo
de 24 h): janela >= 2x o intervalo usual de reinicio voluntario E
atravessando 00:00 UTC; mesmo PID do LAUNCHER do inicio ao fim; zero
bordas perdidas; RAM com inclinacao plana (sem vazamento); sobreviver
a pelo menos uma reconexao do websocket/feed.

Fontes (todas leitura, todas ja existiam no motor):
- work_root/launcher-continuo.jsonl: eventos do launcher
  (runner_commit_episodio, saida_rc_contagem, halt, stop, crash...).
- work_root/episodios/ep-<borda>-a<n>.stdout.txt: EXATAMENTE 1 JSON
  por episodio (o status final e a ultima linha JSON com 'status').
- work_root/episodios/ep-<borda>-a<n>.stderr.txt: linhas market_probe
  e mercado_fechado_decisao (nunca no stdout).
- work_root/token-probe.jsonl: sondas de token; 'reconectado' = o
  socket autenticado caiu e foi reconectado + reautenticado.
- work_root/runner-ram-metrics.csv: ts_epoch,pid,ws_mb do runner.
- work_root/launcher-continuo-estado.json: ultimo_terminal.
- work_root/HALT_SISTEMA, STOP, STOP_DONO: sentinelas (leitura).
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

JANELA_BORDA_S = 900
LIMITE_RAM_MB_H = 5.0
AQUECIMENTO_RAM_S = 2 * 3600
TOLERANCIA_VIRADA_S = 900
MARGEM_LIQUIDACAO_S = 900
STATUS_TERMINAL_OK = ("settled", "no_signal_documented")
STATUS_BLOQUEIO = ("manual_review_unknown",
                   "manual_review_reconnect_diverged")


def parse_linha_stderr(linha):
    """Uma linha do stderr do episodio -> (tipo, conteudo) ou None.

    Tipos: 'market_probe' e 'mercado_fechado_decisao'. Qualquer outra
    linha (texto livre, JSON sem essas chaves, JSON invalido) -> None.
    """
    texto = linha.strip()
    if not texto.startswith("{"):
        return None
    try:
        rec = json.loads(texto)
    except ValueError:
        return None
    if type(rec) is not dict:
        return None
    for chave in ("market_probe", "mercado_fechado_decisao"):
        conteudo = rec.get(chave)
        if type(conteudo) is dict:
            return (chave, conteudo)
    return None


def status_final_stdout(texto):
    """Ultima linha JSON com 'status' (str) do stdout do episodio.

    Mesma regra do launcher: arquivo ausente, run_id invalido ou
    nenhuma linha de status = None (fail-closed).
    """
    status = None
    for ln in texto.splitlines():
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if type(rec) is dict and type(rec.get("status")) is str:
            status = rec["status"]
    return status


def ler_jsonl(caminho):
    """Le um .jsonl com tolerancia: (eventos, linhas_ruins, existe)."""
    caminho = Path(caminho)
    if not caminho.exists():
        return ([], 0, False)
    eventos = []
    ruins = 0
    try:
        texto = caminho.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ([], 0, True)
    for ln in texto.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            rec = json.loads(ln)
        except ValueError:
            ruins += 1
            continue
        if type(rec) is dict:
            eventos.append(rec)
        else:
            ruins += 1
    return (eventos, ruins, True)


def bordas_esperadas(inicio, fim, janela=JANELA_BORDA_S):
    """Bordas M15 em (inicio, fim]: a proxima depois do inicio ate fim."""
    primeira = (int(inicio) // janela + 1) * janela
    return list(range(primeira, int(fim) + 1, janela))


def classifica_borda(borda, status_list, finalize_ts,
                     margem_s=MARGEM_LIQUIDACAO_S):
    """Classifica uma borda esperada a partir dos status dos episodios.

    status_list: status finais de todas as tentativas ep-<borda>-a<n>.
    - 'ok': alguma tentativa terminou settled/no_signal_documented.
    - 'mercado_fechado': tentativa com market_closed (nao e perda).
    - 'bloqueado_manual_review': tentativa com manual_review (nao e
      perda; a borda foi pulada por bloqueio de par).
    - 'incompleto': tentativas sem status terminal e o prazo de
      liquidacao (borda + 900 + margem) ainda nao passou no finalize.
    - 'perdida': sem tentativa com a borda ja passada, ou tentativas
      sem status terminal apos o prazo de liquidacao.
    - 'pendente': sem tentativa e a borda ainda nao passou no finalize.
    """
    if any(s in STATUS_TERMINAL_OK for s in status_list):
        return "ok"
    if "market_closed" in status_list:
        return "mercado_fechado"
    if any(s in STATUS_BLOQUEIO for s in status_list):
        return "bloqueado_manual_review"
    if status_list:
        if finalize_ts > borda + JANELA_BORDA_S + margem_s:
            return "perdida"
        return "incompleto"
    if finalize_ts > borda:
        return "perdida"
    return "pendente"


def inclinacao_mb_h(amostras):
    """Inclinacao por minimos quadrados (MB/h) de [(ts_epoch, mb)].

    None com menos de 2 amostras ou denominador zero.
    """
    pts = sorted(amostras)
    n = len(pts)
    if n < 2:
        return None
    t0 = pts[0][0]
    xs = [float(t - t0) for t, _ in pts]
    ys = [float(mb) for _, mb in pts]
    sx = sum(xs)
    sy = sum(ys)
    sxx = sum(x * x for x in xs)
    sxy = sum(x * y for x, y in zip(xs, ys))
    den = n * sxx - sx * sx
    if den == 0:
        return None
    return ((n * sxy - sx * sy) / den) * 3600.0


def amostras_apos_aquecimento(amostras, inicio, aquecimento_s):
    """Amostras com ts >= inicio + aquecimento."""
    corte = inicio + aquecimento_s
    return [(t, mb) for t, mb in amostras if t >= corte]


def meias_noites_utc(inicio, fim):
    """Instantes 00:00 UTC dentro de [inicio, fim]."""
    dia = 86400
    primeira = int(math.ceil(inicio / dia)) * dia
    return list(range(primeira, int(fim) + 1, dia))


def cruzou_00utc(inicio, fim, tolerancia_s=TOLERANCIA_VIRADA_S):
    """A janela atravessou 00:00 UTC? (ok, motivo, meias_noites).

    Regra: ha uma virada dentro de [inicio, fim], OU o inicio esta
    ate tolerancia_s apos uma virada (a prova comecou NA virada, o
    caso do reopening de domingo 21:00 BRT = 00:00 UTC).
    """
    meias = meias_noites_utc(inicio, fim)
    if meias:
        return (True, "virada dentro da janela", meias)
    ultima = int(math.floor(inicio / 86400)) * 86400
    if 0 <= inicio - ultima <= tolerancia_s:
        return (True, "inicio na virada", [ultima])
    return (False, "sem virada 00:00 UTC na janela", meias)


def _iso(epoch):
    from datetime import datetime, timezone
    try:
        return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _iso_brt(epoch):
    from datetime import datetime, timezone
    try:
        from zoneinfo import ZoneInfo
        fuso = ZoneInfo("America/Sao_Paulo")
    except Exception:
        fuso = timezone.utc
    try:
        return datetime.fromtimestamp(epoch, tz=timezone.utc).astimezone(
            fuso).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _ler_ram_runner(work_root):
    """runner-ram-metrics.csv -> (por_pid, existe).

    por_pid: {pid: [(ts_epoch, ws_mb)]}. Linhas ruins ignoradas.
    """
    caminho = Path(work_root) / "runner-ram-metrics.csv"
    por_pid = {}
    if not caminho.exists():
        return (por_pid, False)
    try:
        with open(caminho, encoding="utf-8", newline="") as fh:
            for linha in csv.DictReader(fh):
                try:
                    ts = int(linha["ts_epoch"])
                    pid = int(linha["pid"])
                    ws = float(linha["ws_mb"])
                except (KeyError, TypeError, ValueError):
                    continue
                por_pid.setdefault(pid, []).append((ts, ws))
    except OSError:
        return (por_pid, True)
    return (por_pid, True)


def analisa_prova(work_root, inicio, fim, *, launcher_pid=None,
                  amostras_ram_launcher=(), launcher_desfecho=None,
                  launcher_morreu=False, parada_planejada=False,
                  finalize_ts=None):
    """Analisa uma prova do item 29 a partir dos arquivos do work_root.

    So leitura. finalize_ts default = fim. Devolve o relatorio (dict)
    com criterios, contagens e veredito PASS/FAIL.
    """
    work_root = Path(work_root)
    if finalize_ts is None:
        finalize_ts = fim
    rel = {
        "prova": {
            "inicio_epoch": int(inicio),
            "fim_epoch": int(fim),
            "duracao_s": int(fim - inicio),
            "inicio_utc": _iso(inicio),
            "fim_utc": _iso(fim),
            "inicio_brt": _iso_brt(inicio),
            "fim_brt": _iso_brt(fim),
        },
        "launcher": {
            "pid": launcher_pid,
            "desfecho": launcher_desfecho,
            "parada_planejada": bool(parada_planejada),
        },
        "criterios": {},
        "bordas": {},
        "reconexoes": {},
        "ram": {},
        "eventos": {},
        "stderr_episodios": {},
        "veredito": "FAIL",
        "motivos_fail": [],
    }
    motivos = rel["motivos_fail"]

    # --- jsonl do launcher ---
    eventos, ruins_jsonl, existe_jsonl = ler_jsonl(
        work_root / "launcher-continuo.jsonl")
    pids_jsonl = sorted({e["pid"] for e in eventos
                         if type(e.get("pid")) is int})
    commit_ev = [e for e in eventos
                 if e.get("evento") == "runner_commit_episodio"]
    diverge = any(e.get("diverge") is True for e in commit_ev)
    declarado = commit_ev[-1].get("declarado") if commit_ev else None
    atual = commit_ev[-1].get("atual") if commit_ev else None
    halts = [e for e in eventos if e.get("evento") == "halt"]
    stops = [e for e in eventos if e.get("evento") == "stop"]
    crashes = [e for e in eventos if e.get("evento") == "crash"]
    rc_contagem = {}
    for e in eventos:
        if e.get("evento") == "saida_rc_contagem":
            contagem = e.get("contagem_rc")
            if type(contagem) is dict:
                rc_contagem = dict(contagem)
    rel["launcher"].update({
        "runner_commit_declarado": declarado,
        "runner_commit_atual": atual,
        "diverge": bool(diverge),
        "pids_no_jsonl": pids_jsonl,
        "jsonl_existe": bool(existe_jsonl),
        "jsonl_linhas_ruins": ruins_jsonl,
    })
    rel["eventos"] = {
        "halt": [{"motivo": e.get("motivo"), "ts": e.get("ts")}
                 for e in halts],
        "stop": [{"sentinela": e.get("sentinela"),
                  "episodios": e.get("episodios")} for e in stops],
        "crash_total": len(crashes),
        "runner_commit_diverge": bool(diverge),
        "rc_contagem": rc_contagem,
    }
    halt_presente = (work_root / "HALT_SISTEMA").exists()

    # --- episodios: stdout (status) + stderr (probe/decisao) ---
    ep_dir = work_root / "episodios"
    por_borda = {}
    probe_contagem = {"open": 0, "closed": 0, "unknown": 0}
    decisao_contagem = {"market_closed": 0, "erro": 0}
    if ep_dir.is_dir():
        for arq in sorted(ep_dir.glob("ep-*.stdout.txt")):
            try:
                borda = int(arq.name.split("-")[1])
            except (IndexError, ValueError):
                continue
            try:
                texto = arq.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            status = status_final_stdout(texto)
            por_borda.setdefault(borda, []).append(status)
        for arq in sorted(ep_dir.glob("ep-*.stderr.txt")):
            try:
                texto = arq.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for linha in texto.splitlines():
                achado = parse_linha_stderr(linha)
                if achado is None:
                    continue
                tipo, conteudo = achado
                if tipo == "market_probe":
                    res = conteudo.get("resultado")
                    if res in probe_contagem:
                        probe_contagem[res] += 1
                else:
                    dec = conteudo.get("decisao")
                    if dec in decisao_contagem:
                        decisao_contagem[dec] += 1
    rel["stderr_episodios"] = {
        "market_probe": probe_contagem,
        "mercado_fechado_decisao": decisao_contagem,
    }

    # --- bordas esperadas x classificacao ---
    esperadas = bordas_esperadas(inicio, fim)
    detalhe = []
    contagem = {"ok": 0, "mercado_fechado": 0,
                "bloqueado_manual_review": 0, "perdida": 0,
                "incompleto": 0, "pendente": 0}
    for borda in esperadas:
        status_list = [s for s in por_borda.get(borda, [])
                       if s is not None]
        classe = classifica_borda(borda, status_list, finalize_ts)
        contagem[classe] += 1
        detalhe.append({
            "borda": borda,
            "borda_utc": _iso(borda),
            "tentativas": len(por_borda.get(borda, [])),
            "status": status_list,
            "classificacao": classe,
        })
    perdidas = contagem["perdida"] + contagem["incompleto"]
    rel["bordas"] = {
        "esperadas": len(esperadas),
        "ok": contagem["ok"],
        "mercado_fechado": contagem["mercado_fechado"],
        "bloqueado_manual_review": contagem["bloqueado_manual_review"],
        "perdida": contagem["perdida"],
        "incompleto": contagem["incompleto"],
        "pendente": contagem["pendente"],
        "detalhe": detalhe,
    }

    # --- reconexoes (token-probe.jsonl) ---
    probes, _, existe_probe = ler_jsonl(work_root / "token-probe.jsonl")
    reconectados = [p for p in probes if p.get("result") == "reconectado"]
    reconectados = [p for p in reconectados
                    if type(p.get("probe_epoch")) in (int, float)
                    and inicio <= p["probe_epoch"] <= fim]
    erros_reconnect = [p for p in probes
                       if p.get("result") == "reconnect_erro"]
    fatais = [p for p in probes if p.get("result") == "fatal"]
    rel["reconexoes"] = {
        "total": len(reconectados),
        "primeira_epoch": (reconectados[0]["probe_epoch"]
                           if reconectados else None),
        "ultima_epoch": (reconectados[-1]["probe_epoch"]
                         if reconectados else None),
        "erros_reconnect": len(erros_reconnect),
        "fatal_token": len(fatais),
        "arquivo_existe": bool(existe_probe),
    }

    # --- RAM: launcher (amostras do harness) + runner (csv) ---
    amostras = sorted(amostras_ram_launcher)
    apos_aq = amostras_apos_aquecimento(amostras, inicio, AQUECIMENTO_RAM_S)
    incl_launcher = inclinacao_mb_h(apos_aq)
    ram_launcher = {
        "amostras": len(amostras),
        "amostras_apos_aquecimento": len(apos_aq),
        "aquecimento_s": AQUECIMENTO_RAM_S,
        "inclinacao_mb_h": incl_launcher,
        "limite_mb_h": LIMITE_RAM_MB_H,
        "rss_inicial_mb": amostras[0][1] if amostras else None,
        "rss_final_mb": amostras[-1][1] if amostras else None,
        "rss_max_mb": max((mb for _, mb in amostras), default=None),
    }
    por_pid, existe_csv = _ler_ram_runner(work_root)
    max_por_episodio = []
    for pid, pts in sorted(por_pid.items()):
        if not pts:
            continue
        ts0 = min(t for t, _ in pts)
        max_por_episodio.append((ts0, max(mb for _, mb in pts)))
    incl_runner = inclinacao_mb_h(max_por_episodio)
    rel["ram"] = {
        "launcher": ram_launcher,
        "runner": {
            "arquivo_existe": bool(existe_csv),
            "episodios": len(max_por_episodio),
            "inclinacao_mb_h": incl_runner,
            "ws_max_mb": max((mb for _, mb in max_por_episodio),
                             default=None),
        },
    }

    # --- estado duravel do launcher ---
    ultimo_terminal = None
    try:
        estado = json.loads(
            (work_root / "launcher-continuo-estado.json").read_text(
                encoding="utf-8"))
        if type(estado) is dict and type(estado.get("ultimo_terminal")) is int:
            ultimo_terminal = estado["ultimo_terminal"]
    except (OSError, ValueError):
        pass
    rel["launcher"]["ultimo_terminal"] = ultimo_terminal
    rel["launcher"]["halt_sistema_presente"] = bool(halt_presente)

    # --- criterios ---
    crit = rel["criterios"]
    pid_ok = (
        launcher_pid is not None
        and not launcher_morreu
        and (not pids_jsonl or pids_jsonl == [launcher_pid])
        and not diverge
    )
    crit["mesmo_pid"] = {
        "ok": bool(pid_ok),
        "detalhe": ("pid %s do inicio ao fim; pids no jsonl: %s"
                    % (launcher_pid, pids_jsonl or "nenhum")),
    }
    if launcher_morreu:
        crit["mesmo_pid"]["detalhe"] += " (launcher morreu no meio)"
    if diverge:
        crit["mesmo_pid"]["detalhe"] += " (runner_commit divergiu)"
    bordas_ok = perdidas == 0 and contagem["ok"] >= 1
    crit["zero_bordas_perdidas"] = {
        "ok": bool(bordas_ok),
        "detalhe": ("%d esperadas, %d ok, %d perdidas, %d incompletas, "
                    "%d mercado fechado, %d bloqueadas"
                    % (len(esperadas), contagem["ok"], contagem["perdida"],
                       contagem["incompleto"], contagem["mercado_fechado"],
                       contagem["bloqueado_manual_review"])),
    }
    if contagem["ok"] < 1:
        crit["zero_bordas_perdidas"]["detalhe"] += (
            " (nenhuma borda terminal de mercado aberto)")
    ram_ok = incl_launcher is not None and incl_launcher <= LIMITE_RAM_MB_H
    crit["ram_plana"] = {
        "ok": bool(ram_ok),
        "detalhe": ("inclinacao launcher %.2f MB/h (limite %.1f) em %d "
                    "amostras apos %dh de aquecimento; runner %.2f MB/h"
                    % (incl_launcher if incl_launcher is not None
                       else float("nan"), LIMITE_RAM_MB_H,
                       len(apos_aq), AQUECIMENTO_RAM_S // 3600,
                       incl_runner if incl_runner is not None
                       else float("nan"))),
    }
    if incl_runner is not None and incl_runner > LIMITE_RAM_MB_H:
        crit["ram_plana"]["ok"] = False
        crit["ram_plana"]["detalhe"] += " (runner acima do limite)"
    recon_ok = len(reconectados) >= 1
    crit["reconexao"] = {
        "ok": bool(recon_ok),
        "detalhe": ("%d reconexao(oes) do websocket sobrevivida(s); "
                    "%d erros de reconnect, %d fatal de token"
                    % (len(reconectados), len(erros_reconnect),
                       len(fatais))),
    }
    cruzou, motivo_virada, meias = cruzou_00utc(inicio, fim)
    crit["cruzou_00utc"] = {
        "ok": bool(cruzou),
        "detalhe": "%s (viradas: %s)" % (
            motivo_virada,
            [ _iso(m) for m in meias ] or "nenhuma"),
    }

    # --- veredito (fail-closed) ---
    if halts or halt_presente:
        motivos.append("halt do sistema: %s" % (
            halts[0].get("motivo") if halts else "HALT_SISTEMA presente"))
    if diverge:
        motivos.append("runner_commit divergiu do declarado")
    if launcher_morreu:
        motivos.append("launcher morreu no meio da prova")
    if not existe_jsonl:
        motivos.append("sem launcher-continuo.jsonl (nenhum evento)")
    if not esperadas:
        motivos.append("janela sem bordas M15 esperadas")
    elif contagem["ok"] == 0 and contagem["mercado_fechado"] == 0:
        motivos.append("nenhum episodio registrado na janela")
    for nome, c in crit.items():
        if not c["ok"]:
            motivos.append("criterio %s: %s" % (nome, c["detalhe"]))
    rel["veredito"] = "PASS" if not motivos else "FAIL"
    return rel


def relatorio_markdown(rel):
    """Renderiza o relatorio (dict) como Markdown."""
    linhas = ["# Prova do item 29 (24/7) - relatorio do harness", ""]
    prova = rel["prova"]
    linhas.append("Janela: %s ate %s (UTC); %s ate %s (BRT); duracao %.1f h."
                  % (prova["inicio_utc"], prova["fim_utc"],
                     prova["inicio_brt"], prova["fim_brt"],
                     prova["duracao_s"] / 3600.0))
    linhas.append("Launcher pid=%s desfecho=%s parada_planejada=%s." % (
        rel["launcher"]["pid"], rel["launcher"]["desfecho"],
        rel["launcher"]["parada_planejada"]))
    linhas.append("")
    linhas.append("## Veredito: %s" % rel["veredito"])
    linhas.append("")
    if rel["motivos_fail"]:
        linhas.append("Motivos do FAIL:")
        for motivo in rel["motivos_fail"]:
            linhas.append("- %s" % motivo)
        linhas.append("")
    linhas.append("## Criterios")
    linhas.append("")
    for nome, c in rel["criterios"].items():
        linhas.append("- %s: %s (%s)" % (
            nome, "OK" if c["ok"] else "FALHOU", c["detalhe"]))
    linhas.append("")
    b = rel["bordas"]
    linhas.append("## Bordas")
    linhas.append("")
    linhas.append("Esperadas: %d; ok: %d; mercado fechado: %d; "
                  "bloqueadas: %d; perdidas: %d; incompletas: %d; "
                  "pendentes: %d." % (
                      b["esperadas"], b["ok"], b["mercado_fechado"],
                      b["bloqueado_manual_review"], b["perdida"],
                      b["incompleto"], b["pendente"]))
    linhas.append("")
    linhas.append("## Reconexoes")
    linhas.append("")
    r = rel["reconexoes"]
    linhas.append("Sobrevividas: %d; erros de reconnect: %d; fatal de "
                  "token: %d." % (r["total"], r["erros_reconnect"],
                                  r["fatal_token"]))
    linhas.append("")
    linhas.append("## RAM")
    linhas.append("")
    rl = rel["ram"]["launcher"]
    rr = rel["ram"]["runner"]
    linhas.append("Launcher: %d amostras (%d apos aquecimento), "
                  "inclinacao %s MB/h (limite %.1f); RSS inicial %s MB, "
                  "final %s MB, max %s MB." % (
                      rl["amostras"], rl["amostras_apos_aquecimento"],
                      ("%.2f" % rl["inclinacao_mb_h"]
                       if rl["inclinacao_mb_h"] is not None else "sem dados"),
                      rl["limite_mb_h"], rl["rss_inicial_mb"],
                      rl["rss_final_mb"], rl["rss_max_mb"]))
    linhas.append("Runner: %d episodios, inclinacao %s MB/h, WS max %s MB."
                  % (rr["episodios"],
                     ("%.2f" % rr["inclinacao_mb_h"]
                      if rr["inclinacao_mb_h"] is not None else "sem dados"),
                     rr["ws_max_mb"]))
    linhas.append("")
    linhas.append("## Eventos")
    linhas.append("")
    ev = rel["eventos"]
    linhas.append("halt: %d; stop: %d; crash: %d; diverge: %s; rc: %s."
                  % (len(ev["halt"]), len(ev["stop"]), ev["crash_total"],
                     ev["runner_commit_diverge"], ev["rc_contagem"]))
    linhas.append("")
    linhas.append("## Stderr dos episodios")
    linhas.append("")
    se = rel["stderr_episodios"]
    linhas.append("market_probe: %s; mercado_fechado_decisao: %s."
                  % (se["market_probe"], se["mercado_fechado_decisao"]))
    linhas.append("")
    return "\n".join(linhas)
