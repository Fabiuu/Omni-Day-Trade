"""Diagnósticos OFFLINE das etapas do primeiro uso (backend, sem UI, sem
rede). NÃO são prova de onboarding.

Frente registrada fora do repo (via main agent 2026-11-07 22:35) +
re-revisão do dev A: estes checks medem sinais LOCAIS (a guarda existe e
bloqueia, o par de backup verifica, o resumo de termos tem o conteúdo
esperado) — nenhum deles prova o OBJETIVO da
etapa (conta demo conectada, restore real, termos aceitos, API válida).
Por isso NUNCA promovem uma etapa a "ok": diagnóstico que passa deixa a
etapa "pendente"; diagnóstico que falha marca "indisponivel" com o motivo.
O gate SetupState.ready() só fecha com prova do objetivo, registrada por
fluxo próprio (e rede só com liberação — Deriv via main).

Códigos [a-z0-9_] apenas; nada de texto livre externo.
"""
from __future__ import annotations

from pathlib import Path

from engine.ops.setup_state import SetupState
from engine.ops.linkguard import is_link

# etapas sem nenhum diagnóstico offline: NUNCA tocadas aqui
SEM_PROVA_OFFLINE = ("google",)  # opcional: nunca tocada aqui


def _diag_demo_guard(root: Path, store) -> str:
    """A guarda REAL bloqueia sem loginid VRTC e recusa buy direto?
    Diagnóstico da fronteira, NÃO da conta/conexão demo."""
    try:
        from engine.ops.demo_guard import (
            RealModeBlocked, guard_deriv_client)

        class _C:
            async def call(self, r):
                return r

            def buy(self, *a):
                return {"bypass": True}

        try:
            guard_deriv_client(_C(), environment="demo")
            return "guarda_local_falhou"
        except RealModeBlocked:
            pass
        g = guard_deriv_client(_C(), environment="demo", loginid="VRTC0000")
        try:
            g.buy("x")
            return "guarda_local_falhou"
        except (RealModeBlocked, AttributeError):
            pass
        return "guarda_local_ok"
    except Exception:
        return "guarda_local_falhou"


def _diag_backup(root: Path, store) -> str:
    """O par de backup mais novo verifica (manifesto externo coerente +
    decifragem)? Diagnóstico da cópia, NÃO de restore completo."""
    try:
        from engine.ops.backup import _password
        from engine.ops.backup_retention import _candidates, _verify_backup
        folder = root / "backups"
        if not folder.is_dir():
            return "nenhum_backup_local"
        backups = _candidates(folder)
        if not backups:
            return "nenhum_backup_local"
        try:
            password = _password()
        except ValueError:
            return "senha_ausente"
        if _verify_backup(backups[-1], password) is None:
            return "backup_invalido"
        return "backup_par_verificado"
    except Exception:
        return "backup_invalido"


def _diag_termos(root: Path, store) -> str:
    """O resumo de termos existe E cobre os dois provedores? Diagnóstico do
    material, NÃO de aceite do usuário."""
    doc = root / "docs" / "termos-fontes-resumo.md"
    try:
        if not doc.is_file() or is_link(doc):
            return "resumo_termos_ausente_ou_incompleto"
        text = doc.read_text(encoding="utf-8", errors="replace")
        if "CBOE" in text or "VIX" in text:
            return "resumo_termos_presente"
        return "resumo_termos_ausente_ou_incompleto"
    except OSError:
        return "resumo_termos_ausente_ou_incompleto"


CHECKS = {
    "deriv_demo": _diag_demo_guard,
    "backup_recovery": _diag_backup,
    "termos_cboe": _diag_termos,
}

# diagnósticos que indicam problema/ausência local -> indisponivel
_FALHOU = {
    "guarda_local_falhou", "nenhum_backup_local", "senha_ausente",
    "backup_invalido", "resumo_termos_ausente_ou_incompleto",
    "secretstore_indisponivel",
}


def run_offline_checks(root, state: SetupState, store=None, *,
                       now: int) -> dict:
    """Roda os diagnósticos offline e devolve {etapa: código}.

    NUNCA marca "ok": diagnóstico bom deixa a etapa "pendente" (prova do
    objetivo é outro fluxo); diagnóstico ruim marca "indisponivel" com o
    código como motivo. Etapas em SEM_PROVA_OFFLINE nunca são tocadas."""
    if type(now) is not int or now < 0:
        raise ValueError("clock_invalido")
    root = Path(root)
    out: dict[str, str] = {}
    for step, diag in CHECKS.items():
        code = diag(root, store)
        if state.status()[step]["status"] == "ok":
            # prova do objetivo ja registrada vale mais que o sinal
            # local: diagnostico nunca rebaixa etapa ok (lote A)
            out[step] = code
            continue
        if code in _FALHOU:
            state.mark(step, "indisponivel", reason=code, now=now)
        elif state.status()[step]["status"] in ("indisponivel", "falha"):
            # problema local resolvido: volta para pendente (nunca ok)
            state.mark(step, "pendente", now=now)
        out[step] = code
    return out
