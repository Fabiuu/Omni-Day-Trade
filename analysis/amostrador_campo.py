"""Amostrador de campo somente-leitura (itens 5, 29 e 31).

Substitui os amostradores soltos que so existiam na pasta de testes do
PC de campo (um por janela, com data e caminho gravados no codigo).
Um instrumento so, parametrizado: le o painel local (HTTP GET de
status) e a lista de processos da instalacao, grava uma linha JSON
por amostra e resume o arquivo no fim (--resumir). Nao instala, nao
reinicia, nao escreve no app e nao abre ordem.

Privacidade: a amostra e montada por whitelist de campos numericos e
booleanos. Linha de comando de processo nunca e gravada: so o papel
classificado, pid/ppid e instante de criacao. Identificador de
conta/contrato, token e texto livre de erro ficam fora mesmo se o
painel os devolver.

Papel do processo: a ordem das regras importa. Nomes de script
especificos casam antes de substrings soltas, porque o relay roda um
script cujo nome contem "continuo" (casaria como motor) e o runner
recebe um argumento cujo nome contem "painel" (casaria como painel).
Classificar por substring solta ja gerou falso "motor duplicado" e
falso "painel duplicado" na leitura de uma janela do item 5.

Uso:
    python -m analysis.amostrador_campo --saida amostras.jsonl \
        --intervalo-s 60 --duracao-s 86400
    python -m analysis.amostrador_campo --resumir amostras.jsonl

--base-url e --app-dir aceitam as variaveis de ambiente
OMNI_PANEL_URL e OMNI_DAY_TRADE_HOME. Sem --app-dir, a lista de
processos vem vazia (amostra so de HTTP). Codigo de saida 0 = ok,
2 = argumento invalido.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

BASE_URL_PADRAO = "http://127.0.0.1:3100"

# (trecho do nome do script, papel). Especifico antes de generico:
# nao reordenar sem teste, a colisao entre relay/motor e
# runner/painel mora exatamente nesta ordem (item 5).
_REGRAS_PAPEL = (
    ("relay_demo_continuo", "relay"),
    ("aceite_1_live_demo", "runner"),
    ("launcher_demo_continuo", "motor"),
    ("stop_server", "stop_server"),
    ("news_runtime_service", "news"),
    ("painel_readonly", "painel"),
    ("iniciar-painel", "painel"),
    ("evidencia", "evidencia"),
)

_CAMPOS_NUMERICOS_RESUMO = (
    "ram_mb", "cpu_omni_pct", "cpu_total_pct", "mem_uso_pct",
    "health_ms", "continuo_ms", "carga_ms",
)


def classifica_papel(linha_comando):
    """Papel do processo a partir da linha de comando (descartada)."""
    texto = str(linha_comando or "").lower()
    for trecho, papel in _REGRAS_PAPEL:
        if trecho in texto:
            return papel
    return "outro"


def _dict(valor):
    return valor if isinstance(valor, dict) else {}


def monta_amostra(relay, continuo, health_http, procs, epoch):
    """Uma amostra por whitelist; entrada fora da lista nao entra."""
    relay = _dict(relay)
    continuo = _dict(continuo)
    decisoes = relay.get("decisoes")
    decisoes = decisoes if isinstance(decisoes, list) else []
    ultima = _dict(decisoes[-1]) if decisoes else {}
    agentes = relay.get("agentes")
    procs_limpos = [
        {
            "pid": p.get("pid"),
            "ppid": p.get("ppid"),
            "papel": p.get("papel") or classifica_papel(
                p.get("linha_comando")),
            "criado": p.get("criado"),
            "ram_mb": round(float(p["ram_mb"]), 2)
            if isinstance(p.get("ram_mb"), (int, float)) else None,
            "cpu_s": round(float(p["cpu_s"]), 3)
            if isinstance(p.get("cpu_s"), (int, float)) else None,
            "cpu_pct": round(float(p["cpu_pct"]), 3)
            if isinstance(p.get("cpu_pct"), (int, float)) else None,
        }
        for p in (procs or []) if isinstance(p, dict)
    ]
    tokei = _dict(relay.get("tokei"))
    return {
        "ts": datetime.fromtimestamp(epoch).astimezone().isoformat(),
        "epoch": round(float(epoch), 3),
        "health_http": health_http,
        "estado_robo": relay.get("estado_robo"),
        "real_ativo": relay.get("real_ativo"),
        "conta_demo_autenticada": relay.get("conta_demo_autenticada"),
        "relay_ts_epoch": relay.get("ts_epoch"),
        "halt_reason": relay.get("halt_reason"),
        "agentes_n": len(agentes) if isinstance(agentes, (list, dict))
        else None,
        "agentes_quorum_dir": relay.get("agentes_quorum_dir"),
        "decisoes_n": len(decisoes),
        "ultima_decisao_ts": ultima.get("ts"),
        "ultima_decisao_quorum": ultima.get("quorum"),
        "tokei_status": tokei.get("status"),
        "tokei_reason": tokei.get("reason_code"),
        "tokei_block": tokei.get("block_new_entries"),
        "continuo_live": continuo.get("live"),
        "continuo_status": continuo.get("status"),
        "gate_reason": continuo.get("gate_reason"),
        "execution_allowed": continuo.get("execution_allowed"),
        "continuo_age_s": continuo.get("age_s"),
        "quorum_dir": continuo.get("quorum_dir"),
        "symbol": continuo.get("symbol"),
        "procs": procs_limpos,
        "ram_mb": round(sum(p["ram_mb"] for p in procs_limpos
                            if isinstance(p.get("ram_mb"), (int, float))), 2)
        if any(isinstance(p.get("ram_mb"), (int, float))
               for p in procs_limpos) else None,
        "cpu_omni_pct": round(sum(p["cpu_pct"] for p in procs_limpos
                                  if isinstance(p.get("cpu_pct"),
                                                (int, float))), 3)
        if any(isinstance(p.get("cpu_pct"), (int, float))
               for p in procs_limpos) else None,
    }


def resumo_amostras(rows):
    """Agregados do jsonl de amostras; linha invalida nao entra."""
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    resumo = {"amostras": len(rows)}
    if not rows:
        return resumo
    epochs = [r["epoch"] for r in rows
              if isinstance(r.get("epoch"), (int, float))]
    if epochs:
        resumo["epoch_inicio"] = min(epochs)
        resumo["epoch_fim"] = max(epochs)
        resumo["duracao_min"] = round((max(epochs) - min(epochs)) / 60, 1)
    for chave in _CAMPOS_NUMERICOS_RESUMO:
        vals = sorted(r[chave] for r in rows
                      if isinstance(r.get(chave), (int, float)))
        if vals:
            resumo[chave] = {
                "media": round(statistics.mean(vals), 2),
                "p95": vals[min(len(vals) - 1, int(0.95 * len(vals)))],
                "pico": vals[-1],
                "min": vals[0],
            }
    resumo["health_200"] = sum(r.get("health_http") == 200 for r in rows)
    resumo["continuo_live"] = sum(
        r.get("continuo_live") is True for r in rows)
    resumo["demo_autenticada"] = sum(
        r.get("conta_demo_autenticada") is True for r in rows)
    resumo["real_ativo"] = sum(r.get("real_ativo") is True for r in rows)
    conjuntos = {
        tuple(sorted(
            (p.get("pid"), p.get("papel"))
            for p in (r.get("procs") or []) if isinstance(p, dict)))
        for r in rows
    }
    resumo["conjuntos_processo"] = len(conjuntos)
    papeis = {}
    for r in rows:
        for p in (r.get("procs") or []):
            if isinstance(p, dict) and p.get("papel"):
                papeis.setdefault(p["papel"], set()).add(p.get("pid"))
    resumo["pids_por_papel"] = {
        papel: len(pids) for papel, pids in sorted(papeis.items())}
    por_papel = {}
    for r in rows:
        for p in (r.get("procs") or []):
            if isinstance(p, dict) and p.get("papel"):
                por_papel.setdefault(p["papel"], []).append(p)
    resumo["ram_cpu_por_papel"] = {}
    for papel, lista in sorted(por_papel.items()):
        entrada = {"amostras_proc": len(lista)}
        for chave in ("ram_mb", "cpu_pct"):
            vals = sorted(p[chave] for p in lista
                          if isinstance(p.get(chave), (int, float)))
            if vals:
                entrada[chave] = {
                    "media": round(statistics.mean(vals), 3),
                    "pico": vals[-1], "min": vals[0], "n": len(vals)}
        resumo["ram_cpu_por_papel"][papel] = entrada
    return resumo


def _get_json(base_url, caminho, timeout_s=10):
    try:
        with urllib.request.urlopen(base_url + caminho,
                                    timeout=timeout_s) as resp:
            return resp.status, json.loads(resp.read())
    except Exception as exc:  # tipo do erro basta; texto pode vazar
        return None, {"erro": type(exc).__name__}


_PS_PROCESSOS = r"""
$base = $env:OMNI_AMOSTRADOR_APP_DIR
$procs = Get-CimInstance Win32_Process | Where-Object {
  $_.ExecutablePath -and
  $_.ExecutablePath.StartsWith($base,
    [System.StringComparison]::OrdinalIgnoreCase) -and
  $_.ProcessId -ne [int]$env:OMNI_AMOSTRADOR_EXCLUIR_PID }
$rows = @()
foreach ($p in $procs) {
  $criado = $null; $ram = $null; $cpu = $null
  try {
    $gp = Get-Process -Id $p.ProcessId -ErrorAction Stop
    $criado = $gp.StartTime.ToString('yyyy-MM-dd HH:mm:ss')
    $ram = [math]::Round($gp.WorkingSet64 / 1MB, 2)
    $cpu = [math]::Round([double]$gp.CPU, 3)
  } catch {}
  $rows += @{pid=[int]$p.ProcessId; ppid=[int]$p.ParentProcessId
             cmd=[string]$p.CommandLine; criado=$criado
             ram_mb=$ram; cpu_s=$cpu}
}
@{procs=$rows} | ConvertTo-Json -Compress -Depth 4
"""


def processos_da_instalacao(app_dir):
    """Processos cujo executavel vive na instalacao (Windows).

    A linha de comando so atravessa esta funcao para virar papel;
    quem chama recebe pid/ppid/papel/criado, nunca o comando.
    """
    if not app_dir or os.name != "nt":
        return []
    env = dict(os.environ)
    env["OMNI_AMOSTRADOR_APP_DIR"] = os.path.abspath(app_dir)
    env["OMNI_AMOSTRADOR_EXCLUIR_PID"] = str(os.getpid())
    try:
        saida = subprocess.run(
            ["powershell", "-NoProfile", "-Command", _PS_PROCESSOS],
            capture_output=True, text=True, timeout=25,
            errors="replace", env=env)
        dados = json.loads(saida.stdout.strip().splitlines()[-1])
        brutos = dados.get("procs") or []
        if isinstance(brutos, dict):
            brutos = [brutos]
    except Exception:
        return []
    return [
        {"pid": p.get("pid"), "ppid": p.get("ppid"),
         "papel": classifica_papel(p.get("cmd")),
         "criado": p.get("criado"), "ram_mb": p.get("ram_mb"),
         "cpu_s": p.get("cpu_s")}
        for p in brutos if isinstance(p, dict)
    ]


_CPU_ANTERIOR = {}


def enriquece_cpu_pct(procs, epoch, anterior=None):
    """cpu_pct por processo pelo delta de cpu_s entre amostras.

    Primeira amostra de um pid nao tem delta: cpu_pct fica None,
    nunca zero inventado. Percentual de um nucleo (100 = 1 core).
    """
    anterior = _CPU_ANTERIOR if anterior is None else anterior
    saida = []
    vistos = set()
    for p in (procs or []):
        if not isinstance(p, dict):
            continue
        p = dict(p)
        pid, cpu_s = p.get("pid"), p.get("cpu_s")
        if pid is not None:
            vistos.add(pid)
        prev = anterior.get(pid)
        if (prev and isinstance(cpu_s, (int, float))
                and epoch > prev[0] and cpu_s >= prev[1]):
            p["cpu_pct"] = round(
                100.0 * (cpu_s - prev[1]) / (epoch - prev[0]), 3)
        if pid is not None and isinstance(cpu_s, (int, float)):
            anterior[pid] = (epoch, cpu_s)
        saida.append(p)
    for pid in list(anterior):
        if pid not in vistos:
            del anterior[pid]
    return saida


def coleta(base_url, app_dir, buscar=_get_json,
           listar_processos=processos_da_instalacao, agora=time.time):
    t0 = agora()
    _, relay = buscar(base_url, "/api/forex/relay/status")
    carga_ms = round((agora() - t0) * 1000, 1)
    _, continuo = buscar(base_url, "/api/continuo/status")
    health_http, _ = buscar(base_url, "/health", timeout_s=5)
    epoch = agora()
    amostra = monta_amostra(
        relay, continuo, health_http,
        enriquece_cpu_pct(listar_processos(app_dir), epoch), epoch)
    amostra["carga_ms"] = carga_ms
    return amostra


def roda(base_url, app_dir, saida, intervalo_s, duracao_s,
         coletar=coleta, dormir=time.sleep, agora=time.time):
    """Grava amostras ate duracao_s; devolve quantas gravou."""
    inicio = agora()
    gravadas = 0
    with open(saida, "a", encoding="utf-8") as arq:
        while True:
            t0 = agora()
            try:
                registro = coletar(base_url, app_dir)
            except Exception as exc:
                registro = {"epoch": round(agora(), 3),
                            "erro": type(exc).__name__}
            arq.write(json.dumps(registro) + "\n")
            arq.flush()
            gravadas += 1
            if agora() - inicio >= duracao_s:
                return gravadas
            resto = intervalo_s - (agora() - t0)
            if resto > 0:
                dormir(resto)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Amostrador de campo somente-leitura "
                    "(itens 5, 29 e 31).")
    parser.add_argument("--saida", help="jsonl de amostras (append)")
    parser.add_argument("--resumir", help="jsonl existente para resumir")
    parser.add_argument("--intervalo-s", type=float, default=60.0)
    parser.add_argument("--duracao-s", type=float, default=3600.0)
    parser.add_argument(
        "--base-url",
        default=os.environ.get("OMNI_PANEL_URL", BASE_URL_PADRAO))
    parser.add_argument(
        "--app-dir", default=os.environ.get("OMNI_DAY_TRADE_HOME"))
    args = parser.parse_args(argv)
    if bool(args.saida) == bool(args.resumir):
        parser.error("informe exatamente um de --saida ou --resumir")
    if args.intervalo_s <= 0 or args.duracao_s < 0:
        parser.error("--intervalo-s > 0 e --duracao-s >= 0")
    if args.resumir:
        rows = []
        with open(args.resumir, encoding="utf-8",
                  errors="replace") as arq:
            for linha in arq:
                try:
                    rows.append(json.loads(linha))
                except ValueError:
                    continue
        print(json.dumps(resumo_amostras(rows), sort_keys=True))
        return 0
    roda(args.base_url, args.app_dir, args.saida,
         args.intervalo_s, args.duracao_s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
