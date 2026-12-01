"""Cliente de polling do PC (frente F, patch 3). Só conexão de SAÍDA: o PC
pergunta ao relay, o relay nunca chama o PC. Módulo PURO: o transporte real
(HTTPS) é injetado pelo chamador e não existe aqui; o sleep também é do
chamador (poll_once só devolve next_delay_s). Sem rede, sem processo.

Fluxo de um ciclo:
1. transport.fetch() -> {"beat": <batida assinada>, "commands": [...]}.
   A resposta do relay é DADO não confiável. A batida assinada (HMAC, seq
   crescente, horário próximo) é a ÚNICA prova de que o relay está vivo e
   atualiza o link; resposta vazia sem batida válida NÃO conta como vivo.
2. Cada comando passa por CommandGate.handle (assinatura, dono, dispositivo,
   validade, replay, journal). STOP_ALL roda primeiro. No máximo MAX_COMMANDS.
3. transport.post_acks(resultados) devolve os resultados ao relay. Se o POST
   falhar nada é perdido: o relay reenvia o comando não confirmado e o gate
   devolve o resultado anterior (replay), sem executar de novo.
Falha de fetch ou batida inválida: backoff exponencial com teto (5 s até
300 s), link envelhece e novas entradas bloqueiam pelo link_state. Reconexão
nunca rearma PARAR TUDO."""
from __future__ import annotations

import hmac
import time

from engine.bridge import contract
from engine.bridge.pc_cloud_bridge import HeartbeatMonitor

MAX_COMMANDS = 20
POLL_INTERVAL_S = 5.0
BEAT_MAX_SKEW_S = 60
BEAT_FIELDS = ("v", "server_seq", "server_ts", "device", "signature")


def make_beat(key: bytes, *, device: str, server_seq: int,
              server_ts: int) -> dict:
    """Lado relay (usado nos testes e no relay): batida assinada."""
    beat = {"v": contract.CONTRACT_VERSION, "server_seq": server_seq,
            "server_ts": server_ts, "device": device}
    beat["signature"] = contract._sign(beat, key)
    return beat


class PollClient:
    def __init__(self, gate: contract.CommandGate, transport, key: bytes, *,
                 clock=None) -> None:
        self.gate = gate
        self.transport = transport
        self._key = contract._key(key)
        self._clock = clock or time.time
        self.last_beat_at: float | None = None
        self.last_server_seq = -1
        self._backoff = HeartbeatMonitor()

    # -- link ------------------------------------------------------------
    def link(self) -> dict:
        """Para GuardedExecutor(link_provider=client.link)."""
        return contract.link_state(self.last_beat_at, float(self._clock()))

    def _beat_ok(self, beat) -> bool:
        try:
            if (not isinstance(beat, dict) or set(beat) != set(BEAT_FIELDS)
                    or beat["v"] != contract.CONTRACT_VERSION
                    or beat["device"] != self.gate.device
                    or type(beat["server_seq"]) is not int
                    or type(beat["server_ts"]) is not int):
                return False
            sig = beat["signature"]
            if not isinstance(sig, str) or len(sig) != 64:
                return False
            if not hmac.compare_digest(contract._sign(beat, self._key), sig):
                return False
            if abs(int(self._clock()) - beat["server_ts"]) > BEAT_MAX_SKEW_S:
                return False
            return beat["server_seq"] > self.last_server_seq  # anti-replay
        except (ValueError, TypeError, KeyError):
            return False

    # -- ciclo -----------------------------------------------------------
    def _fail(self) -> dict:
        return {"ok": False, "results": [],
                "next_delay_s": self._backoff.next_retry_s()}

    def poll_once(self) -> dict:
        try:
            resp = self.transport.fetch()
        except Exception:
            return self._fail()
        if not isinstance(resp, dict) or not self._beat_ok(resp.get("beat")):
            return self._fail()
        self.last_server_seq = resp["beat"]["server_seq"]
        self.last_beat_at = float(self._clock())
        self._backoff.attempts = 0
        cmds = resp.get("commands")
        cmds = cmds[:MAX_COMMANDS] if isinstance(cmds, list) else []
        # PARAR TUDO primeiro; ordem original preservada dentro de cada grupo.
        cmds = sorted(cmds, key=lambda c: 0 if isinstance(c, dict)
                      and c.get("command") == "STOP_ALL" else 1)
        results = [self.gate.handle(c) for c in cmds]
        if results:
            try:
                self.transport.post_acks(results)
            except Exception:
                pass  # relay reenvia, gate responde por replay
        return {"ok": True, "results": results,
                "next_delay_s": POLL_INTERVAL_S}
