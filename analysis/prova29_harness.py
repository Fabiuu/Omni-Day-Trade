"""Harness da prova do item 29 (24/7): roda e acompanha o launcher.

So stdlib. Nao edita o motor: so LE o work_root e dispara/para o
launcher pelos caminhos suportados dele (spawn + PARAR TUDO via stop
server). Nenhum segredo e escrito em arquivo ou log (o --pin e
redigido em toda saida do harness).

Uso normal (Cloud Shell, DEMO, depois das 21h; ver analysis/README.md):
  python3 analysis/prova29_harness.py --runner-root <checkout> \
    --runner-commit <40 hex da main> --work-root <dir> --db-path <db> \
    --pin "$PIN" --duracao-min 420 --saida ./prova29-20261206

Se o Cloud Shell reiniciar no meio, retoma com:
  python3 analysis/prova29_harness.py --anexar --saida ./prova29-20261206

Saida: relatorio.json + relatorio.md com os criterios e o veredito
PASS/FAIL. Codigo de saida 0 = PASS, 1 = FAIL.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis import prova29  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
LAUNCHER_PY = REPO / "scripts" / "launcher_demo_continuo.py"
_HEX40 = re.compile(r"^[0-9a-f]{40}$")


def amostra_ram_linux(pid):
    """(rss_mb, fds) do PID no Linux via /proc; (None, None) se indisponivel."""
    try:
        texto = Path("/proc/%d/status" % pid).read_text(encoding="utf-8")
    except OSError:
        return (None, None)
    rss = None
    for linha in texto.splitlines():
        if linha.startswith("VmRSS:"):
            partes = linha.split()
            try:
                rss = float(partes[1]) / 1024.0
            except (IndexError, ValueError):
                rss = None
            break
    try:
        fds = len(list(Path("/proc/%d/fd" % pid).iterdir()))
    except OSError:
        fds = None
    return (rss, fds)


def pid_vivo(pid):
    """True se o PID existe (mesmo sem permissao para sinalizar)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def parar_via_stop_server(porta, timeout=10.0):
    """POST PARAR TUDO no stop server do launcher (loopback).

    Devolve (ok, status_http, corpo). ok=False sem rede/servidor.
    """
    url = "http://127.0.0.1:%d/forex/demo/stop" % porta
    req = urllib.request.Request(url, data=b"", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return (True, resp.status, resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        try:
            corpo = exc.read().decode("utf-8", "replace")
        except Exception:
            corpo = ""
        return (False, exc.code, corpo)
    except Exception as exc:
        return (False, None, type(exc).__name__)


def argv_launcher(args):
    """Monta o argv do launcher a partir dos argumentos do harness."""
    argv = [sys.executable, "-I", "-B", "-u", str(LAUNCHER_PY),
            "--runner-root", args.runner_root,
            "--runner-commit", args.runner_commit,
            "--work-root", args.work_root,
            "--db-path", args.db_path]
    if args.evidence:
        argv += ["--evidence", args.evidence]
    if args.pin:
        argv += ["--pin", args.pin]
    else:
        argv += ["--pin-dpapi", args.pin_dpapi]
    argv += ["--symbols", args.symbols,
             "--service", args.service, "--username", args.username,
             "--llm-service", args.llm_service,
             "--llm-username", args.llm_username,
             "--max-minutes", str(args.max_minutes),
             "--stop-port", str(args.stop_port)]
    if args.news_db:
        argv += ["--news-db", args.news_db]
    if args.news_status:
        argv += ["--news-status", args.news_status]
    return argv


def argv_redigido(argv):
    """Copia do argv com --pin/--pin-dpapi redigidos (nunca em log)."""
    saida = []
    redigir = False
    for item in argv:
        if redigir:
            saida.append("***")
            redigir = False
            continue
        saida.append(item)
        if item in ("--pin", "--pin-dpapi"):
            redigir = True
    return saida


def salva_estado_atomicamente(caminho, estado):
    """Grava o estado do harness (tmp + os.replace)."""
    caminho = Path(caminho)
    tmp = caminho.with_suffix(".tmp")
    tmp.write_text(json.dumps(estado, sort_keys=True), encoding="utf-8")
    os.replace(tmp, caminho)


def carrega_estado(caminho):
    """Le o estado do harness; None se ausente/corrompido."""
    try:
        estado = json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if type(estado) is not dict:
        return None
    if type(estado.get("inicio")) not in (int, float):
        return None
    if type(estado.get("launcher_pid")) is not int:
        return None
    return estado


def desfecho_launcher_stdout(caminho):
    """Ultimo {"launcher_continuo": desfecho} do stdout do launcher."""
    try:
        texto = Path(caminho).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    desfecho = None
    for linha in texto.splitlines():
        linha = linha.strip()
        if not linha.startswith("{"):
            continue
        try:
            rec = json.loads(linha)
        except ValueError:
            continue
        if type(rec) is dict and rec.get("launcher_continuo"):
            desfecho = rec["launcher_continuo"]
    return desfecho


def _launcher_morreu(eventos, pid_vivo_agora, parada_iniciada):
    """O launcher morreu (vs saiu limpo por stop/exit_after_current)."""
    if pid_vivo_agora or parada_iniciada:
        return False
    for evento in eventos:
        if evento.get("evento") in ("stop", "exit_after_current"):
            return False
    return True


def parse_epoch(valor):
    """Epoch (float) ou ISO 8601 -> float epoch; None se invalido."""
    if valor is None:
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        pass
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            from datetime import timezone
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def valida_args_spawn(args):
    """Valida os argumentos do modo spawn; devolve lista de erros."""
    erros = []
    if bool(args.pin) == bool(args.pin_dpapi):
        erros.append("informe exatamente um de --pin / --pin-dpapi")
    if not _HEX40.match(args.runner_commit or ""):
        erros.append("--runner-commit precisa ter 40 hex")
    if not args.work_root or not Path(args.work_root).is_dir():
        erros.append("--work-root precisa existir: %s" % args.work_root)
    if not args.db_path:
        erros.append("--db-path e obrigatorio no modo spawn")
    if not args.runner_root or not Path(args.runner_root).is_dir():
        erros.append("--runner-root precisa existir: %s" % args.runner_root)
    if not (1 <= args.max_minutes <= 60):
        erros.append("--max-minutes precisa estar entre 1 e 60")
    if args.duracao_min <= 0:
        erros.append("--duracao-min precisa ser positivo")
    return erros


def executar_prova(args, *, agora=time.time, dormir=time.sleep,
                   popen=subprocess.Popen, amostra_ram=amostra_ram_linux,
                   parar=parar_via_stop_server,
                   matar=lambda pid, sig: os.kill(pid, sig)):
    """Roda/acompanha a prova e devolve (codigo_saida, relatorio).

    agora/dormir/popen/amostra_ram/parar/matar sao injetaveis para
    teste (padrao: tempo real, subprocess, /proc, stop server, kill).
    """
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    estado_path = saida / "estado.json"
    work_root = Path(args.work_root) if args.work_root else None
    fim_planejado = None
    amostras = []
    eventos_vistos = []
    offset_jsonl = 0
    launcher_pid = None
    proc = None
    inicio = None
    parada_iniciada = False
    metodo_parada = None
    launcher_morreu = False
    motivo_fim_antecipado = None

    def _salva_estado(fim):
        salva_estado_atomicamente(estado_path, {
            "inicio": inicio,
            "fim_planejado": fim,
            "duracao_min": (fim - inicio) / 60.0 if inicio else None,
            "launcher_pid": launcher_pid,
            "work_root": str(work_root),
            "stop_port": args.stop_port,
            "runner_commit": getattr(args, "runner_commit", None),
            "amostras_ram_launcher": [[t, mb] for t, mb in amostras],
        })

    def _cauda_jsonl():
        nonlocal offset_jsonl
        caminho = work_root / "launcher-continuo.jsonl"
        try:
            tamanho = caminho.stat().st_size
        except OSError:
            return []
        if tamanho < offset_jsonl:
            offset_jsonl = 0
        try:
            with open(caminho, "rb") as fh:
                fh.seek(offset_jsonl)
                dados = fh.read()
                offset_jsonl = fh.tell()
        except OSError:
            return []
        novos = []
        for linha in dados.decode("utf-8", "replace").splitlines():
            linha = linha.strip()
            if not linha:
                continue
            try:
                rec = json.loads(linha)
            except ValueError:
                continue
            if type(rec) is dict:
                novos.append(rec)
        return novos

    def _log(msg):
        print("[prova29] %s" % msg, flush=True)

    if args.anexar:
        estado = carrega_estado(estado_path)
        if estado is not None:
            inicio = estado["inicio"]
            launcher_pid = estado["launcher_pid"]
            fim_planejado = estado["fim_planejado"]
            amostras = [(float(t), float(mb)) for t, mb
                        in estado.get("amostras_ram_launcher", [])]
            args.work_root = estado.get("work_root") or args.work_root
            args.stop_port = estado.get("stop_port", args.stop_port)
            if not args.work_root:
                print("prova29: estado.json sem work_root; informe "
                      "--work-root", file=sys.stderr)
                return (2, None)
            work_root = Path(args.work_root)
        else:
            inicio = parse_epoch(args.inicio)
            if (inicio is None or args.launcher_pid is None
                    or not args.work_root):
                print("prova29: --anexar sem estado.json precisa de "
                      "--inicio (epoch ou ISO), --launcher-pid e "
                      "--work-root", file=sys.stderr)
                return (2, None)
            launcher_pid = args.launcher_pid
            work_root = Path(args.work_root)
            fim_planejado = inicio + args.duracao_min * 60.0
        _log("anexado: launcher pid=%s inicio=%s" % (launcher_pid, inicio))
    else:
        erros = valida_args_spawn(args)
        if erros:
            for erro in erros:
                print("prova29: %s" % erro, file=sys.stderr)
            return (2, None)
        inicio = agora()
        fim_planejado = inicio + args.duracao_min * 60.0
        argv = argv_launcher(args)
        _log("spawn launcher (redigido): %s" % argv_redigido(argv))
        stdout_fh = open(saida / "launcher.stdout.txt", "ab")
        stderr_fh = open(saida / "launcher.stderr.txt", "ab")
        try:
            proc = popen(argv, stdout=stdout_fh, stderr=stderr_fh,
                         cwd=str(REPO))
        finally:
            stdout_fh.close()
            stderr_fh.close()
        launcher_pid = proc.pid
        _log("launcher pid=%s inicio=%s fim_planejado=%s" % (
            launcher_pid, inicio, fim_planejado))
        _salva_estado(fim_planejado)

    fim = fim_planejado
    # --- loop de acompanhamento ---
    while True:
        t = agora()
        if t >= fim:
            break
        vivo = pid_vivo(launcher_pid)
        if proc is not None:
            try:
                if proc.poll() is not None:
                    vivo = False
            except Exception:
                pass
        if not vivo:
            motivo_fim_antecipado = "launcher saiu (pid sumiu)"
            break
        rss, _fds = amostra_ram(launcher_pid)
        if rss is not None:
            amostras.append((t, rss))
            _salva_estado(fim)
        novos = _cauda_jsonl()
        eventos_vistos.extend(novos)
        if any(e.get("evento") == "halt" for e in novos):
            motivo_fim_antecipado = "halt do sistema"
            break
        if any(e.get("evento") == "runner_commit_diverge"
               for e in novos):
            motivo_fim_antecipado = "runner_commit divergiu"
            break
        if any(e.get("evento") == "stop" for e in novos):
            motivo_fim_antecipado = "stop externo (sentinela)"
            break
        if (work_root / "HALT_SISTEMA").exists():
            motivo_fim_antecipado = "HALT_SISTEMA presente"
            break
        _log("t=%.0f pid=%s vivo rss=%s MB eventos=%d" % (
            t, launcher_pid,
            ("%.1f" % rss) if rss is not None else "?",
            len(eventos_vistos)))
        dormir(args.intervalo_amostra_s)

    # --- parada planejada (so se o launcher segue vivo) ---
    fim_efetivo = fim
    if motivo_fim_antecipado is None and pid_vivo(launcher_pid):
        fim_efetivo = agora()
        ok, status, _corpo = parar(args.stop_port)
        _log("stop server: ok=%s status=%s" % (ok, status))
        if ok:
            metodo_parada = "stop_server"
            parada_iniciada = True
        else:
            metodo_parada = "sigterm (stop server falhou)"
            try:
                matar(launcher_pid, signal.SIGTERM)
            except OSError:
                pass
        espera_fim = args.espera_fim_s
        t0 = agora()
        while pid_vivo(launcher_pid) and agora() - t0 < espera_fim:
            dormir(5.0)
        if pid_vivo(launcher_pid):
            # SIGTERM (gracioso) antes do SIGKILL.
            try:
                matar(launcher_pid, signal.SIGTERM)
            except OSError:
                pass
            metodo_parada = (metodo_parada or "") + " + sigterm"
            t0 = agora()
            while pid_vivo(launcher_pid) and agora() - t0 < 30.0:
                dormir(1.0)
        if pid_vivo(launcher_pid):
            try:
                matar(launcher_pid, signal.SIGKILL)
            except OSError:
                pass
            metodo_parada = (metodo_parada or "") + " + sigkill"
            t0 = agora()
            while pid_vivo(launcher_pid) and agora() - t0 < 30.0:
                dormir(1.0)
        _log("launcher parado (%s)" % metodo_parada)
    elif motivo_fim_antecipado is not None:
        fim_efetivo = agora()
        _log("fim antecipado: %s" % motivo_fim_antecipado)
    else:
        fim_efetivo = agora()

    # --- finalizacao: analise + relatorio ---
    eventos_finais, _, _ = prova29.ler_jsonl(
        work_root / "launcher-continuo.jsonl")
    todos_eventos = eventos_vistos + [e for e in eventos_finais
                                      if e not in eventos_vistos]
    vivo_fim = pid_vivo(launcher_pid)
    if not parada_iniciada:
        launcher_morreu = _launcher_morreu(
            todos_eventos, vivo_fim, parada_iniciada)
    desfecho = desfecho_launcher_stdout(saida / "launcher.stdout.txt")
    rel = prova29.analisa_prova(
        work_root, inicio, fim_efetivo, launcher_pid=launcher_pid,
        amostras_ram_launcher=amostras, launcher_desfecho=desfecho,
        launcher_morreu=launcher_morreu,
        parada_planejada=parada_iniciada, finalize_ts=agora())
    rel["harness"] = {
        "fim_planejado_epoch": int(fim),
        "fim_efetivo_epoch": int(fim_efetivo),
        "motivo_fim_antecipado": motivo_fim_antecipado,
        "metodo_parada": metodo_parada,
        "saida": str(saida),
    }
    (saida / "relatorio.json").write_text(
        json.dumps(rel, indent=2, sort_keys=True, ensure_ascii=False)
        + "\n", encoding="utf-8")
    (saida / "relatorio.md").write_text(
        prova29.relatorio_markdown(rel) + "\n", encoding="utf-8")
    with open(saida / "amostras-ram.csv", "w", encoding="utf-8") as fh:
        fh.write("ts_epoch,rss_mb\n")
        for t, mb in amostras:
            fh.write("%d,%.1f\n" % (int(t), mb))
    _salva_estado(fim)
    _log("veredito: %s (relatorio em %s)" % (rel["veredito"], saida))
    for motivo in rel["motivos_fail"]:
        _log("  FAIL: %s" % motivo)
    return (0 if rel["veredito"] == "PASS" else 1, rel)


def _parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="Harness da prova do item 29 (24/7), DEMO.")
    p.add_argument("--repo", default=str(REPO))
    p.add_argument("--runner-root", default=None)
    p.add_argument("--runner-commit", default=None)
    p.add_argument("--work-root", default=None)
    p.add_argument("--db-path", default=None)
    p.add_argument("--evidence", default="")
    p.add_argument("--pin", default="")
    p.add_argument("--pin-dpapi", default="")
    p.add_argument("--symbols", default="frxEURUSD")
    p.add_argument("--service", default="")
    p.add_argument("--username", default="")
    p.add_argument("--llm-service", default="")
    p.add_argument("--llm-username", default="")
    p.add_argument("--max-minutes", type=int, default=30)
    p.add_argument("--news-db", default="")
    p.add_argument("--news-status", default="")
    p.add_argument("--stop-port", type=int, default=8137)
    p.add_argument("--saida", required=True)
    p.add_argument("--duracao-min", type=float, default=420.0)
    p.add_argument("--intervalo-amostra-s", type=float, default=60.0)
    p.add_argument("--espera-fim-s", type=float, default=1800.0)
    p.add_argument("--anexar", action="store_true")
    p.add_argument("--launcher-pid", type=int, default=None)
    p.add_argument("--inicio", default=None)
    args = p.parse_args(argv)
    if args.runner_root is None:
        args.runner_root = args.repo
    return args


def main(argv=None):
    args = _parse_args(argv)
    codigo, _rel = executar_prova(args)
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
