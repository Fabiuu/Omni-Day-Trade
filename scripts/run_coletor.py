"""Bounded collector runner: fonte aprovada CBOE VIX.

Uso de CBOE: decisão registrada FORA do repo (canal do dono).

Só roda no ambiente do dono. Rede moderada: cooldowns conservadores do
http_fetchers.default_fetchers.
A fila local da ponte exige --key-file (0600, 32 bytes) — segredo fora de
args/log. Teto de 2h por execução; erro de fonte latcha na fonte (sem loop
apertado)."""
import argparse, os, stat, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.bridge.pc_cloud_bridge import LocalQueue
from engine.ops.coletor_fontes import collect
from engine.ops import http_fetchers

MAX_RUNTIME_S = 7200
CYCLE_S = 300


def _read_key(path: str) -> bytes:
    p = Path(path)
    if p.is_symlink():
        raise ValueError("key-file não pode ser symlink")
    if sys.platform != "win32":
        # POSIX: dono-only obrigatório. Windows: stat não expõe ACL — a
        # proteção fica na pasta do perfil do usuário; symlink e tamanho
        # seguem verificados nos dois.
        mode = stat.S_IMODE(p.stat().st_mode)
        if mode != 0o600:
            raise ValueError("key-file precisa ser 0600")
    raw = p.read_bytes()
    if len(raw) != 32:
        raise ValueError("key-file precisa ter exatamente 32 bytes")
    return raw


def main(queue_dir, key_file):
    key = _read_key(key_file)
    Path(queue_dir).mkdir(parents=True, exist_ok=True)
    queue = LocalQueue(queue_dir)
    # fetchers criados UMA vez: o cooldown mora na closure de cada fetcher;
    # recriar a cada ciclo zeraria o cooldown
    fetchers = http_fetchers.default_fetchers()
    end = time.monotonic() + MAX_RUNTIME_S
    while time.monotonic() < end:
        out = collect(fetchers, queue, key, now=int(time.time()))
        print(f"coletor: {out['accepted']} aceitos, "
              f"{len(out['queued'])} enfileirados, "
              f"falhas: {sorted(out['failed'])}")
        time.sleep(min(CYCLE_S, max(0, end - time.monotonic())))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--queue-dir', required=True,
                   help='diretório raiz existente onde fica bridge_queue.jsonl')
    p.add_argument('--key-file', required=True)
    a = p.parse_args()
    main(a.queue_dir, a.key_file)
