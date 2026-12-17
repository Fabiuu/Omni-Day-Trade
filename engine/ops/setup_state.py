"""Estado de configuração do "primeiro uso" (backend offline, sem UI).

Frente do dono (via main agent 2026-11-07): acompanhar as etapas de
setup — deriv_demo, api_keys, backup_recovery, termos_cboe
(obrigatorias) e google (opcional, backup no Drive do usuario) — com mensagens de
status HONESTAS: nunca "conectado" sem prova.

Regras:
- status "ok" EXIGE evidência: dict com "proof" (código [a-z0-9_] do teste
  que passou) e "checked_at" (epoch). Sem prova, o status não vira ok.
- status "indisponivel"/"falha" exigem "reason" (código [a-z0-9_]). Dado
  ausente nunca é apresentado como sucesso.
- arquivo JSON com schema + digest sha256 verificado na leitura (adulterado
  = estado zerado, nunca crash), tmp único O_EXCL + replace, sob file lock.
- nenhum segredo aqui: segredos moram no SecretStore (DPAPI). Aqui só
  status, códigos e epochs.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from pathlib import Path

from engine.ops.durable_json import write_text_durable
from engine.ops.linkguard import is_link
from engine.ops.filelock import file_lock

SCHEMA = "omnidayt.setup_state.v1"
# Lancamento publico: Google/Drive e OPCIONAL (backup local basta) e
# nao bloqueia o primeiro uso; etapa fantasma removida. Estado antigo
# com etapa desconhecida e ignorado na leitura (migracao silenciosa).
REQUIRED_STEPS = ("deriv_demo", "api_keys", "backup_recovery",
                  "termos_cboe")
OPTIONAL_STEPS = ("google",)
STEPS = REQUIRED_STEPS + OPTIONAL_STEPS
STATUS_VALUES = ("pendente", "ok", "indisponivel", "falha")
_CODE_RE = re.compile(r"^[a-z0-9_]{1,64}$")


def _digest(body: dict) -> str:
    return hashlib.sha256(json.dumps(
        body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _empty() -> dict:
    return {step: {"status": "pendente"} for step in STEPS}


class SetupState:
    """Estado persistente das etapas de primeiro uso."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_path = str(self.path) + ".lock"

    def _write(self, steps: dict) -> None:
        body = {"schema": SCHEMA, "steps": steps}
        body["digest"] = _digest(body)
        # durable_json: tmp único, fsync, replace, fsync do dir. (O código
        # anterior fechava o fd duas vezes ao falhar.)
        write_text_durable(self.path, json.dumps(body, ensure_ascii=False))

    def _read(self) -> dict:
        if not self.path.exists() or is_link(self.path):
            return _empty()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("schema") != SCHEMA:
                return _empty()
            digest = data.get("digest")
            if type(digest) is not str:
                return _empty()
            body = {k: v for k, v in data.items() if k != "digest"}
            try:
                ok = hmac.compare_digest(
                    digest.encode("ascii"),
                    _digest(body).encode("ascii"))
            except (UnicodeEncodeError, ValueError, TypeError):
                ok = False
            if not ok:
                return _empty()  # adulterado: zera, não crasha
            steps = data.get("steps")
            if not isinstance(steps, dict):
                return _empty()
            out = _empty()
            for step, entry in steps.items():
                if step in STEPS and isinstance(entry, dict) and \
                        entry.get("status") in STATUS_VALUES:
                    out[step] = entry
            return out
        except (OSError, ValueError, UnicodeDecodeError):
            return _empty()

    def mark(self, step: str, status: str, *, proof: str | None = None,
             reason: str | None = None, now: int) -> None:
        """Marca etapa. ok exige proof+now; indisponivel/falha exigem
        reason. Códigos [a-z0-9_] apenas — nada de texto livre externo."""
        if step not in STEPS:
            raise ValueError("etapa_desconhecida")
        if status not in STATUS_VALUES:
            raise ValueError("status_invalido")
        if type(now) is not int or now < 0:
            raise ValueError("clock_invalido")
        entry: dict = {"status": status, "updated_at": now}
        if status == "ok":
            if not proof or not _CODE_RE.match(proof):
                raise ValueError("ok_sem_prova")  # nunca "conectado" sem prova
            entry["proof"] = proof
            entry["checked_at"] = now
        elif status in ("indisponivel", "falha"):
            if not reason or not _CODE_RE.match(reason):
                raise ValueError("motivo_obrigatorio")
            entry["reason"] = reason
        with file_lock(self._lock_path):
            steps = self._read()
            steps[step] = entry
            self._write(steps)

    def status(self) -> dict:
        """Visão honesta: só o que tem prova consta como ok."""
        with file_lock(self._lock_path):
            return self._read()

    def ready(self) -> bool:
        """True quando as etapas OBRIGATORIAS têm ok com prova.

        Opcionais (google) nunca bloqueiam usuario novo sem conta
        Google: o app local + SQLite local funciona ponta a ponta.
        """
        status = self.status()
        return all(status[s]["status"] == "ok" and "proof" in status[s]
                   for s in REQUIRED_STEPS)

    def pending(self) -> list[str]:
        status = self.status()
        return [s for s in REQUIRED_STEPS
                if status[s]["status"] != "ok"]
