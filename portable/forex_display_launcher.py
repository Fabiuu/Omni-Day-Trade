"""Manual local display launcher, no trading process or external connection."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import urlopen
import webbrowser


def main():
    root=Path(__file__).resolve().parent
    python=root/'.venv'/'Scripts'/'python.exe' if os.name=='nt' else root/'.venv'/'bin'/'python'
    node=shutil.which('node')
    if not python.is_file() or not node or not (root/'web'/'.next'/'BUILD_ID').is_file():
        print('Prepare as dependências e o build antes. Leia LEIA_PRIMEIRO.txt.');return 1
    sockets=[]
    try:
        for port in (8011,3011):
            sock=socket.socket();sockets.append(sock)
            # POSIX TIME_WAIT may linger after our server stops. Never reuse on Windows.
            if os.name != 'nt':
                try:sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                except (AttributeError,OSError):pass  # Optional on unsupported socket adapters.
            sock.bind(('127.0.0.1',port))
    except OSError:
        print('Portas 8011/3011 ocupadas. Nenhum processo existente foi encerrado.');return 1
    finally:
        for sock in sockets:sock.close()
    env=dict(os.environ,OMNIDAYT_API_URL='http://127.0.0.1:8011',NEXT_TELEMETRY_DISABLED='1')
    processes=[]
    try:
        processes.append(subprocess.Popen([str(python),'-m','uvicorn','engine.api.forex_readonly:app','--host','127.0.0.1','--port','8011'],cwd=root,env=env))
        processes.append(subprocess.Popen([node,'node_modules/next/dist/bin/next','start','-H','127.0.0.1','-p','3011'],cwd=root/'web',env=env))
        deadline=time.monotonic()+20
        ready=False
        while time.monotonic()<deadline:
            if any(p.poll() is not None for p in processes):raise RuntimeError('startup_failed')
            try:
                with urlopen('http://127.0.0.1:3011',timeout=1) as response:
                    ready=response.status==200
            except OSError:pass
            if ready:break
            time.sleep(.2)
        if not ready:raise RuntimeError('startup_timeout')
        print('DEMO, VISUALIZAÇÃO SOMENTE LEITURA. Não executa o motor nem envia ordens.')
        print('Sem fontes configuradas, o painel mostra indisponível. Nenhum token é necessário.')
        print('CTRL+C nesta janela encerra os dois servidores desta sessão.')
        webbrowser.open('http://127.0.0.1:3011')
        while all(p.poll() is None for p in processes):time.sleep(.5)
        return 1
    except KeyboardInterrupt:return 0
    except Exception:
        print('Falha de partida. Nenhum processo de trading foi iniciado.');return 1
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill();process.wait(timeout=5)


if __name__=='__main__':raise SystemExit(main())
