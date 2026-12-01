"""B4: health alert com cooldown. SÓ PREPARA: devolve o alerta para o dono do
transporte (alerts.AlertQueue do dev); este módulo nunca envia nada. Sem
segredos e sem dados brutos: o texto leva só tipo, estado e timestamps.
Cooldown por tipo; transição de estado sempre alerta uma vez."""
from __future__ import annotations

import math
import re

COOLDOWN_S = 1800.0  # 30 min por tipo (sem tempestade de alerta)
ALLOWED_KINDS = frozenset({
    "engine_down", "bridge_stale", "backup_failed", "disk_pressure",
    "supervisor_latched", "restore_failed",
})
_MAX_TEXT = 200
ALLOWED_STATES = frozenset({
    "ok", "degraded", "stale", "disconnected", "down", "failed", "latched",
})
# fontes do painel de saude: tipo dinamico 'fonte_<nome>' (nome fixo [a-z0-9_])
_FONTE_RE = re.compile(r"fonte_[a-z0-9_]{1,40}")
_ESTADO_FONTE = {"OK": "ok", "ATENCAO": "degraded", "FALHA": "failed"}


class HealthAlerter:
    def __init__(self, *, cooldown_s: float = COOLDOWN_S):
        if not math.isfinite(cooldown_s) or cooldown_s <= 0:
            raise ValueError("cooldown inválido")
        self.cooldown_s = cooldown_s
        self._last_sent: dict[str, float] = {}
        self._last_state: dict[str, str] = {}

    def prepare(self, kind: str, state: str, now: float) -> dict | None:
        """Retorna {"kind","state","text","prepared_at"} ou None (cooldown).
        kind fora da allowlist ou estado vazio falha fechado."""
        if kind not in ALLOWED_KINDS and not _FONTE_RE.fullmatch(kind):
            raise ValueError("tipo de alerta fora da allowlist")
        if state not in ALLOWED_STATES:
            raise ValueError("estado fora do enum da máquina de estados")
        if not math.isfinite(now) or now < 0:
            raise ValueError("clock inválido")
        transitioned = self._last_state.get(kind) != state
        self._last_state[kind] = state
        last = self._last_sent.get(kind)
        if not transitioned and last is not None and now - last < self.cooldown_s:
            return None
        self._last_sent[kind] = now
        text = f"[omnidayt] {kind}: {state} @ {int(now)}"[:_MAX_TEXT]
        return {"kind": kind, "state": state, "text": text,
                "prepared_at": int(now), "sent": False}


def alertas_novos_de_fontes(alerter: "HealthAlerter", fontes: dict, now: float) -> list:
    """Alertas preparados (com cooldown) para as fontes do painel de saude.
    Fonte sem estado conhecido (SEM_REGISTRO) e ignorada. Nunca envia."""
    out = []
    for nome in sorted(fontes):
        estado = _ESTADO_FONTE.get((fontes[nome] or {}).get("estado"))
        kind = "fonte_" + re.sub(r"[^a-z0-9_]", "_", str(nome).lower())[:40]
        if estado is None or not _FONTE_RE.fullmatch(kind):
            continue
        if estado == "ok" and alerter._last_state.get(kind) in (None, "ok"):
            alerter._last_state[kind] = "ok"
            continue
        alerta = alerter.prepare(kind, estado, now)
        if alerta is not None:
            out.append(alerta)
    return out
