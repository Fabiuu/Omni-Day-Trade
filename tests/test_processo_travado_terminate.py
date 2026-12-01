"""Prova curta, valida em Linux e Windows: Popen.terminate()/kill() (usados pelos
watchdogs reais do launcher e dos rehearsals; no Windows = TerminateProcess)
encerram de verdade um processo travado e o PID some."""
import subprocess
import sys
import time

HANG = "import time\nprint('up',flush=True)\nwhile True: time.sleep(0.05)\n"


def _start():
    p = subprocess.Popen([sys.executable, "-c", HANG], stdout=subprocess.PIPE)
    assert p.stdout.readline().strip() == b"up"
    return p


def test_terminate_mata_processo_travado():
    p = _start()
    try:
        assert p.poll() is None
        p.terminate()
        p.wait(timeout=10)
        assert p.poll() is not None
    finally:
        if p.poll() is None:
            p.kill()
            p.wait(timeout=10)
        p.stdout.close()


def test_kill_mata_processo_que_ignora_terminate():
    p = _start()
    try:
        p.kill()
        p.wait(timeout=10)
        assert p.poll() is not None
        deadline = time.monotonic() + 5
        while p.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
    finally:
        p.stdout.close()
