"""Relay de REFERÊNCIA em memória (frente F, patch 5). Só para testes e para
fixar o comportamento esperado do relay real: não é o relay de produção, não
abre rede e perde tudo ao reiniciar. O relay real guarda este estado no
Postgres (docs/F-relay-spec.md). O celular simulado usa panel_command e
panel_state."""
from __future__ import annotations

import time

from engine.bridge import contract, poller, telemetry

STOP_VALIDITY_S = 120   # folga para pequenas diferenças de relógio
MAX_DELIVER = poller.MAX_COMMANDS


class RelayRef:
    def __init__(self, key: bytes, *, device: str, owner: str, clock=None):
        self._key = contract._key(key)
        self.device, self.owner = device, owner
        self._clock = clock or time.time
        self.server_seq = 0
        self.commands: dict[str, dict] = {}   # id -> {envelope,state,result}
        self.last_batch_seq = 0
        self.snapshot, self.snapshot_at = None, None
        self.last_poll_at = None
        self.gaps = 0
        self._n = 0

    # -- celular -----------------------------------------------------------
    def panel_command(self, command: str, params=None, *,
                      expected_version: int = 0) -> dict:
        self._n += 1
        try:
            env = contract.make_command(
                command, params or {}, self._key, owner=self.owner,
                device=self.device, expected_version=expected_version,
                nonce=f"n{self._n}-{int(self._clock())}",
                now=int(self._clock()),
                validity_s=STOP_VALIDITY_S if command == "STOP_ALL" else 60)
        except ValueError:
            return {"accepted": False}
        self.commands[env["id"]] = {"envelope": env, "state": "queued",
                                    "result": None}
        return {"accepted": True, "id": env["id"], "state": "queued"}

    def panel_state(self) -> dict:
        now = float(self._clock())
        link = contract.link_state(self.last_poll_at, now)
        snap_age = None if self.snapshot_at is None else now - self.snapshot_at
        return {"link": link, "snapshot": self.snapshot,
                "snapshot_age_s": snap_age,
                "commands": {i: c["state"] for i, c in self.commands.items()},
                "gaps": self.gaps}

    # -- PC ----------------------------------------------------------------
    def poll(self) -> dict:
        now = int(self._clock())
        self.server_seq += 1
        self.last_poll_at = float(self._clock())
        out = []
        for c in self.commands.values():
            env = c["envelope"]
            if c["state"] in ("queued", "delivered"):
                if now >= env["expires_at"]:
                    c["state"] = "expired"
                    continue
                c["state"] = "delivered"
                out.append(env)  # reentrega até haver ACK
        return {"beat": poller.make_beat(self._key, device=self.device,
                                         server_seq=self.server_seq,
                                         server_ts=now),
                "commands": out[:MAX_DELIVER]}

    def post_acks(self, results) -> None:
        for r in results:
            c = self.commands.get(r.get("id")) if isinstance(r, dict) else None
            if c is None or c["state"] in ("acked", "uncertain", "rejected"):
                continue  # idempotente; ACK de id desconhecido é ignorado
            st = r.get("state")
            c["result"] = r
            c["state"] = st if st in ("executed", "uncertain",
                                      "rejected") else "uncertain"
            if c["state"] == "executed":
                c["state"] = "acked"

    def post_batch(self, batch) -> dict:
        v = contract.verify_batch(batch, self._key, self.last_batch_seq)
        if not v["ok"]:
            return v
        bad = telemetry.validate_snapshot(batch.get("snapshot", {}))
        if bad:
            return {"ok": False, "reason": f"snapshot_{bad}"}
        self.last_batch_seq = v["seq"]
        self.gaps += 1 if v["gap"] else 0
        self.snapshot, self.snapshot_at = batch["snapshot"], float(self._clock())
        return v
