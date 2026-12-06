"""Testes do harness da prova do item 29 (monitor/spawn/CLI).

Hermeticos: relogio falso, popen falso, stop server falso (loopback
local) e processos `sleep` reais apenas como PID vivo. Sem rede
externa, sem motor.
"""
import json
import os
import signal
import subprocess
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from analysis import prova29
from analysis.prova29_harness import (
    argv_redigido,
    carrega_estado,
    desfecho_launcher_stdout,
    executar_prova,
    parar_via_stop_server,
    amostra_ram_linux,
    parse_epoch,
    pid_vivo,
    salva_estado_atomicamente,
    valida_args_spawn,
    _parse_args,
)

PID_TESTE = 4242
COMMIT = "a" * 40


def _epoch(iso):
    return int(datetime.fromisoformat(iso).replace(
        tzinfo=timezone.utc).timestamp())


INICIO = _epoch("2026-12-07T00:00:00+00:00")


class RelogioFalso:
    """Relogio injetavel: agora() le, sleep() avanca sem esperar."""

    def __init__(self, inicio):
        self.agora = float(inicio)

    def __call__(self):
        return self.agora

    def sleep(self, segundos):
        self.agora += float(segundos)


def _args_base(tmp_path, work_root, **kw):
    args = _parse_args([
        "--work-root", str(work_root),
        "--db-path", str(tmp_path / "teste.db"),
        "--runner-commit", COMMIT,
        "--pin", "pin-falso",
        "--saida", str(tmp_path / "saida"),
    ])
    for chave, valor in kw.items():
        setattr(args, chave, valor)
    return args


def _work_root_pass(tmp_path, inicio, fim, pid):
    """work_root sintetico de uma prova PASS (mesma construcao do
    teste de analise, com o pid dado)."""
    raiz = Path(tmp_path) / "work"
    (raiz / "episodios").mkdir(parents=True, exist_ok=True)
    bordas = prova29.bordas_esperadas(inicio, fim)
    linhas = []
    for i, borda in enumerate(bordas):
        linhas.append({
            "evento": "runner_commit_episodio", "episodio": i + 1,
            "declarado": "abcdef123456", "atual": "abcdef123456",
            "diverge": False, "pid": pid, "ts": borda - 100.0})
        (raiz / "episodios" / ("ep-%d-a1.stdout.txt" % borda)).write_text(
            '{"status": "settled", "orders_sent": 0}\n', encoding="utf-8")
        (raiz / "episodios" / ("ep-%d-a1.stderr.txt" % borda)).write_text(
            '{"market_probe": {"resultado": "open", "utc_epoch": %d}}\n'
            % borda, encoding="utf-8")
    (raiz / "launcher-continuo.jsonl").write_text(
        "".join(json.dumps(e, sort_keys=True) + "\n" for e in linhas),
        encoding="utf-8")
    (raiz / "launcher-continuo-estado.json").write_text(
        '{"ultimo_terminal": %d}' % bordas[-1], encoding="utf-8")
    (raiz / "token-probe.jsonl").write_text(
        json.dumps({"type": "TOKEN_PROBE", "run_id": "ep-teste",
                    "pid": pid, "probe_epoch": inicio + 3600,
                    "result": "reconectado"}, sort_keys=True) + "\n",
        encoding="utf-8")
    linhas_csv = ["ts_epoch,pid,ws_mb"]
    for borda in bordas:
        linhas_csv.append("%d,%d,200.0" % (borda, pid))
    (raiz / "runner-ram-metrics.csv").write_text(
        "\n".join(linhas_csv) + "\n", encoding="utf-8")
    return raiz


def test_amostra_ram_linux_pid_proprio():
    rss, fds = amostra_ram_linux(os.getpid())
    assert rss is not None and rss > 0
    assert fds is not None and fds >= 0


def test_amostra_ram_linux_pid_morto():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert amostra_ram_linux(proc.pid) == (None, None)
    assert pid_vivo(proc.pid) is False
    assert pid_vivo(os.getpid()) is True


def test_parar_via_stop_server_ok():
    pedidos = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            pedidos.append(self.path)
            corpo = json.dumps({"stopped": True}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def log_message(self, *a):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    porta = servidor.server_address[1]
    fio = threading.Thread(target=servidor.serve_forever, daemon=True)
    fio.start()
    try:
        ok, status, corpo = parar_via_stop_server(porta, timeout=5.0)
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert ok is True
    assert status == 200
    assert json.loads(corpo)["stopped"] is True
    assert pedidos == ["/forex/demo/stop"]


def test_parar_via_stop_server_sem_servidor():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
    ok, status, _corpo = parar_via_stop_server(porta, timeout=2.0)
    assert ok is False
    assert status is None


def test_argv_redigido():
    argv = ["python", "launcher.py", "--pin", "segredo",
            "--pin-dpapi", "outro", "--symbols", "frxEURUSD"]
    redigido = argv_redigido(argv)
    assert "segredo" not in redigido
    assert "outro" not in redigido
    assert redigido.count("***") == 2
    assert "frxEURUSD" in redigido


def test_parse_epoch():
    assert parse_epoch("1700000000") == 1700000000.0
    assert parse_epoch("2026-12-07T00:00:00+00:00") == float(INICIO)
    assert parse_epoch("lixo") is None
    assert parse_epoch(None) is None


def test_valida_args_spawn(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    args = _args_base(tmp_path, work)
    assert valida_args_spawn(args) == []
    args.pin = ""
    assert any("pin" in e for e in valida_args_spawn(args))
    args.pin = "x"
    args.runner_commit = "curto"
    assert any("40 hex" in e for e in valida_args_spawn(args))
    args.runner_commit = COMMIT
    args.max_minutes = 61
    assert any("max-minutes" in e for e in valida_args_spawn(args))


def test_estado_round_trip_e_corrompido(tmp_path):
    caminho = tmp_path / "estado.json"
    salva_estado_atomicamente(caminho, {"inicio": 1.0, "launcher_pid": 7})
    assert carrega_estado(caminho)["launcher_pid"] == 7
    caminho.write_text("{invalido", encoding="utf-8")
    assert carrega_estado(caminho) is None
    assert carrega_estado(tmp_path / "falta.json") is None


def test_desfecho_launcher_stdout(tmp_path):
    caminho = tmp_path / "out.txt"
    caminho.write_text(
        '{"launcher_continuo": "odt_efetivas"}\n'
        '{"launcher_continuo": "stop", "detalhe": "STOP"}\n',
        encoding="utf-8")
    assert desfecho_launcher_stdout(caminho) == "stop"
    assert desfecho_launcher_stdout(tmp_path / "falta.txt") is None


def test_executar_anexar_pass(tmp_path):
    """Attach mode com work_root PASS: veredito PASS, relatorio escrito."""
    fim = INICIO + 7 * 3600
    sono = subprocess.Popen([sys.executable, "-c",
                             "import time; time.sleep(120)"])
    try:
        raiz = _work_root_pass(tmp_path, INICIO, fim, sono.pid)
        relogio = RelogioFalso(INICIO)
        mortos = []

        def matar(pid, sig):
            mortos.append((pid, sig))
            os.kill(pid, sig)
            try:
                # Espera a morte real (o relogio e falso; sem isto o
                # pid_vivo seguinte ainda veria o processo vivo).
                sono.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass

        args = _args_base(tmp_path, raiz, anexar=True,
                          launcher_pid=sono.pid, inicio=float(INICIO),
                          duracao_min=420.0, intervalo_amostra_s=60.0,
                          espera_fim_s=10.0)
        codigo, rel = executar_prova(
            args, agora=relogio, dormir=relogio.sleep,
            amostra_ram=lambda pid: (100.0, 10),
            parar=lambda porta: (True, 200, '{"stopped": true}'),
            matar=matar)
        assert codigo == 0, rel["motivos_fail"]
        assert rel["veredito"] == "PASS"
        assert (tmp_path / "saida" / "relatorio.json").exists()
        assert (tmp_path / "saida" / "relatorio.md").exists()
        assert (tmp_path / "saida" / "amostras-ram.csv").exists()
        assert (tmp_path / "saida" / "estado.json").exists()
        assert mortos and mortos[0][0] == sono.pid
        assert mortos[0][1] == signal.SIGTERM
        assert all(sig != signal.SIGKILL for _pid, sig in mortos)
        assert rel["harness"]["metodo_parada"] == "stop_server + sigterm"
    finally:
        if sono.poll() is None:
            sono.kill()
        sono.wait()


def test_executar_spawn_mecanica(tmp_path):
    """Spawn mode com launcher falso: argv certo, estado e relatorio
    escritos, parada via stop server tentada."""
    fim = INICIO + 7 * 3600
    raiz = Path(tmp_path) / "work"
    (raiz / "episodios").mkdir(parents=True, exist_ok=True)
    relogio = RelogioFalso(INICIO)
    chamadas = []
    sonos = []

    class ProcFalso:
        def __init__(self, argv):
            self.argv = argv
            sono = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(120)"])
            sonos.append(sono)
            self.pid = sono.pid
            self._sono = sono

        def poll(self):
            return self._sono.poll()

    def popen_falso(argv, **kw):
        chamadas.append(argv)
        return ProcFalso(argv)

    try:
        args = _args_base(tmp_path, raiz, duracao_min=0.05,
                          intervalo_amostra_s=1.0, espera_fim_s=10.0)
        codigo, rel = executar_prova(
            args, agora=relogio, dormir=relogio.sleep,
            popen=popen_falso,
            amostra_ram=lambda pid: (100.0, 10),
            parar=lambda porta: (True, 200, '{"stopped": true}'),
            matar=lambda pid, sig: os.kill(pid, sig))
        assert len(chamadas) == 1
        argv = chamadas[0]
        assert "--runner-commit" in argv
        assert argv[argv.index("--runner-commit") + 1] == COMMIT
        assert argv[argv.index("--pin") + 1] == "pin-falso"
        assert codigo == 1  # work_root vazio: FAIL honesto
        assert rel["veredito"] == "FAIL"
        assert (tmp_path / "saida" / "relatorio.json").exists()
        assert (tmp_path / "saida" / "estado.json").exists()
        estado = carrega_estado(tmp_path / "saida" / "estado.json")
        assert estado["launcher_pid"] == sonos[0].pid
    finally:
        for sono in sonos:
            if sono.poll() is None:
                sono.kill()
            sono.wait()


def test_executar_spawn_sem_pin_recusa(tmp_path):
    raiz = Path(tmp_path) / "work"
    raiz.mkdir()
    args = _args_base(tmp_path, raiz, pin="")
    codigo, rel = executar_prova(args, agora=RelogioFalso(INICIO),
                                 dormir=RelogioFalso(INICIO).sleep)
    assert codigo == 2
    assert rel is None


def test_executar_anexar_sem_estado_precisa_args(tmp_path):
    raiz = Path(tmp_path) / "work"
    raiz.mkdir()
    args = _args_base(tmp_path, raiz, anexar=True)
    codigo, rel = executar_prova(args, agora=RelogioFalso(INICIO),
                                 dormir=RelogioFalso(INICIO).sleep)
    assert codigo == 2
    assert rel is None
