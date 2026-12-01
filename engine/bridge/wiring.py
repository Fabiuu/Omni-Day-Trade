"""Montagem do lado PC da ponte (integração dos patches F2 e F6). Módulo
PURO: sem rede, sem processo. Junta StopLatch + CommandGate +
GuardedExecutor e, quando houver transporte injetado, PollClient.

Regra do F6: o CommandGate SEMPRE usa db_path fixo do PC (ao lado do banco
principal, via fixed_gate_db_path) — nunca ":memory:" nem arquivo novo a
cada start, senão o latch PARAR TUDO não sobrevive a reinício do processo
ou do PC.

Não altera Executor nem demo_guard: REAL continua barrado por demo_guard.
"""
from __future__ import annotations

from pathlib import Path

from engine.bridge import contract
from engine.bridge.integration import GuardedExecutor, stop_ack
from engine.bridge.poller import PollClient

GATE_DB_NAME = "bridge_gate.db"


def fixed_gate_db_path(database_path) -> Path:
    """Caminho fixo do journal do CommandGate: ao lado do banco principal."""
    return Path(database_path).expanduser().with_name(GATE_DB_NAME)


def _stale_link() -> dict:
    """Sem transporte não há batida: link sempre obsoleto, entradas
    bloqueadas (fail-closed)."""
    return {"state": "OFFLINE", "age_s": None, "allow_new_entries": False}


def build_pc_side(key: bytes, *, owner: str, device: str, db_path,
                  executor, transport=None, clock=None,
                  status_callback=None, version_callback=None) -> dict:
    """Monta o lado PC: latch + gate (+ poll) + executor protegido.

    - db_path: fixo do PC; ":memory:" ou vazio é recusado, porque o latch
      PARAR TUDO precisa sobreviver a reinício (F6).
    - executor: Executor do motor; sai embrulhado em GuardedExecutor —
      nenhuma ORDEM NOVA passa com PARAR TUDO ativo ou link obsoleto;
      wait_result e recover_open_orders passam direto (contratos abertos
      nunca são cancelados).
    - transport: cliente HTTPS injetável; sem ele o PollClient não é
      criado e o link fica permanentemente obsoleto (entradas bloqueadas).
    """
    path_str = str(db_path)
    if not path_str.strip() or path_str == ":memory:":
        raise ValueError("CommandGate exige db_path fixo (nunca :memory:)")
    latch = contract.StopLatch()
    gate = contract.CommandGate(
        key, owner=owner, device=device, db_path=path_str,
        stop_callback=stop_ack(latch), status_callback=status_callback,
        version_callback=version_callback, clock=clock, latch=latch)
    poll = (PollClient(gate, transport, key, clock=clock)
            if transport is not None else None)
    link_provider = poll.link if poll is not None else _stale_link
    guarded = GuardedExecutor(executor, latch, link_provider)
    return {"latch": latch, "gate": gate, "poll": poll, "executor": guarded}
