"""Ponto de entrada manual: python -m engine.launcher --data-dir PASTA.

Só DEMO. Nenhuma instalação, nenhum início com o Windows. O trabalho do motor
é injetado: por ora um worker ocioso (sem rede) até a fiação do dev A.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from engine.ops.demo_guard import RealModeBlocked
from .controller import AlreadyRunning, Launcher, describe_lock_owner


def idle_work(stop):
    while not stop.wait(1.0):
        pass


def _lower_priority():
    if os.name == "nt":
        from engine.launcher.win_api import kernel32
        k32 = kernel32()
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00004000)  # BELOW_NORMAL


ALERTA_TEXTO = "ATENCAO: acerto abaixo do break-even por 3 dias (so aviso)"


def _alerta_queda_poll(work_dir, tray_holder, ultimo_status, parar,
                       intervalo_s=60.0):
    """Thread daemon: le work/alerta-queda.json e mostra o aviso no
    tooltip da bandeja; sem alerta restaura o ultimo status. Best effort,
    NUNCA derruba nada e nunca bloqueia compra."""
    import threading
    from engine.reporting_desempenho import le_alerta

    def _fundo():
        ativo = False
        while True:
            try:
                tray = tray_holder.get("tray")
                al = le_alerta(work_dir)
                if tray is not None and hasattr(tray, "set_status"):
                    if al is True and not ativo:
                        tray.set_status(ALERTA_TEXTO)
                        ativo = True
                    elif al is not True and ativo:
                        if ultimo_status:
                            tray.set_status(*ultimo_status[0])
                        ativo = False
            except Exception:
                pass
            if parar is not None:
                if parar.wait(intervalo_s):
                    return
            else:
                import time
                time.sleep(intervalo_s)
    threading.Thread(target=_fundo, name="omni-alerta-queda",
                     daemon=True).start()


def main(argv=None, *, work=idle_work, tray_factory=None):
    p = argparse.ArgumentParser(prog="Omni Day Trade")
    p.add_argument("--data-dir", required=True)
    p.add_argument("--environment", choices=["demo", "real"], default="demo")
    # Aviso de queda (so aviso): pasta work do runner com alerta-queda.json.
    p.add_argument("--work-dir", default=None)
    a = p.parse_args(argv)
    data = Path(a.data_dir)
    data.mkdir(parents=True, exist_ok=True)
    lock_path = data / "omnidayt.lock"
    tray_holder = {}
    ultimo_status = []

    def on_status(status, *, state, error_class):
        # Toda transição é BUFFERIZADA e repetida no on_ready: uma morte na
        # partida (tray ainda nem criada) NUNCA se perde. set_status é
        # TRÍSTATO: True aplicou, None pendente (run aplica após NIM_ADD),
        # False/sem método = FALHA DE UI: marca ui_status_failed e faz
        # fallback VISÍVEL no console (se a bandeja era o único aviso de
        # coletor morto, o console carrega a falha). NUNCA alegamos "UI
        # atualizada".
        ultimo_status[:] = [(status, error_class)]
        tray = tray_holder.get("tray")
        if tray is None:
            return  # ainda não criada: o replay do on_ready entrega
        aplicado = tray.set_status(status, error_class) if hasattr(tray, "set_status") else False
        if aplicado is False:
            app.ui_status_failed = True
            print(f"[ui] AVISO '{status}' NÃO chegou à bandeja "
                  f"(erro={error_class or '-'}); o estado real é: {state}.",
                  file=sys.stderr)

    try:
        app = Launcher(work, lock_path, environment=a.environment,
                       low_priority=_lower_priority, on_status=on_status)
    except RealModeBlocked:
        print("REAL bloqueado: beta/demo, função indisponível.", file=sys.stderr)
        return 2
    if tray_factory is None:
        if os.name != "nt":
            print("Bandeja só no Windows.", file=sys.stderr)
            return 3
        from .win_tray import Tray as tray_factory
    try:
        app.start()
    except AlreadyRunning:
        # Fallback ASSISTIDO (Dev A): NUNCA encerramos processo - o arquivo
        # de trava não prova propriedade do PID (pode ser reutilizado).
        # Conferimos PID/exe/cmdline AO VIVO e ORIENTAMOS o usuário.
        dono = describe_lock_owner(lock_path)
        if dono is None:
            print("Omni Day Trade já está aberto, mas o PID da trava não está "
                  "vivo; tente de novo (a trava é varrida automaticamente).",
                  file=sys.stderr)
            return 4
        exe = dono["exe"] or "(executável não conferível nesta plataforma)"
        cmd = dono["cmdline"] or "(linha de comando não conferível)"
        print(f"Omni Day Trade já está aberto (PID {dono['pid']}; "
              f"exe: {exe}; cmdline: {cmd}). Feche pela bandeja dessa "
              "instância. Se ela não coopera E os dados acima CONFIRMAREM "
              f"que é o Omni Day Trade, encerre o processo {dono['pid']} pelo "
              "Gerenciador de Tarefas (cleanup dela NÃO garantido). Se NÃO "
              "confirmarem, a trava é suspeita: confira antes de removê-la "
              "manualmente.", file=sys.stderr)
        return 4
    def on_quit():
        # quit() False = parada PENDENTE (recurso vivo): a janela/bandeja
        # CONTINUAM acessíveis (status 'failed_pending' já foi ao tray via
        # on_status) e rc5 fica travado em clean_exit. quit() True = nada
        # vivo: aí sim a bandeja encerra (clean_exit decide rc0/rc5).
        if app.quit():
            tray.stop()

    tray = tray_factory("Omni Day Trade (DEMO)", app.on_open, on_quit)
    tray_holder["tray"] = tray
    # tray_ok só vira True quando o ícone foi criado de verdade (on_ready(True)).
    def on_ready(ok):
        app.tray_ok = bool(ok)
        # Replay do último status bufferizado: morte/falha ANTES do ícone
        # existir chega à tray assim que ela existe de verdade. Falha de
        # entrega aqui também é falha de UI marcada + fallback no console.
        tray = tray_holder.get("tray")
        if ok and tray is not None and ultimo_status:
            aplicado = tray.set_status(*ultimo_status[0]) if hasattr(tray, "set_status") else False
            if aplicado is False:
                app.ui_status_failed = True
                print(f"[ui] AVISO '{ultimo_status[0][0]}' NÃO chegou à bandeja "
                      f"(erro={ultimo_status[0][1] or '-'}).", file=sys.stderr)
    if a.work_dir:
        _alerta_queda_poll(a.work_dir, tray_holder, ultimo_status, None)
    try:
        shown = tray.run(on_ready)
    finally:
        app.quit()
    if shown is False or not app.tray_ok and shown is not True:
        print("Não foi possível criar o ícone da bandeja; encerrado sem esconder nada.",
              file=sys.stderr)
        return 6
    return 0 if app.clean_exit is not False else 5


if __name__ == "__main__":
    raise SystemExit(main())
