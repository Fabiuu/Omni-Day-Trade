"""Fluxo de primeiro uso: cada etapa só vira "ok" com PROVA DO OBJETIVO.

Frente registrada fora do repo (via main agent 2026-11-08 03:20): fechar o
fluxo em SetupState com clientes INJETADOS — fakes nos testes; os reais só
entram com liberação (Deriv via main agent, sempre demo). Este módulo NÃO
faz rede: quem constrói o cliente define o acesso.

Prova do objetivo por etapa:
- google: client.verify_account() precisa devolver dict com
  verified=True — qualquer outra coisa = falha, nunca "conectado";
- deriv_demo: ambiente demo/paper/backtest + loginid com forma validada
  pela demo_guard (t1e, decisão registrada: prefixo nao e trava) E
  verificacao de SESSAO obrigatoria: client.verify_session()
  precisa devolver dict com authenticated=True (auth atual), is_virtual
  exatamente True e loginid idêntico ao validado (identidade vinculada).
  Cliente sem verificador NUNCA vira ok — atributos locais não provam
  conta. REAL é bloqueado em qualquer caminho: RealModeBlocked sobe e a
  etapa fica "falha" com reason real_bloqueado;
- termos_cboe: accept() precisa ser True (ação explícita do usuário no
  fluxo de UI futuro) — o objetivo da etapa É o aceite;
- backup_recovery: verifier() precisa ser True (restore de teste real:
  produção injeta verify_restore em pasta vazia temporária). verifier()
  pode devolver um codigo de falha [a-z0-9_] no lugar de False para o
  motivo especifico nao se perder (lote A); qualquer outro valor vira
  restore_falhou.

Etapas sem cliente injetado não são tocadas (ficam como estão).
"""
from __future__ import annotations

import re

from engine.ops.demo_guard import (
    RealModeBlocked, assert_demo_environment, assert_demo_loginid)
from engine.ops.setup_state import SetupState


def _google_step(state: SetupState, client, now: int) -> str:
    try:
        info = client.verify_account()
    except Exception:
        state.mark("google", "falha", reason="google_verificacao_falhou",
                   now=now)
        return "google_verificacao_falhou"
    if isinstance(info, dict) and info.get("verified") is True:
        state.mark("google", "ok", proof="google_conta_verificada", now=now)
        return "ok"
    state.mark("google", "falha", reason="google_sem_verificacao", now=now)
    return "google_sem_verificacao"


def _deriv_step(state: SetupState, client, now: int) -> str:
    # REAL bloqueado em qualquer caminho: ambiente real/ausente ou
    # loginid sem forma de identificador levantam RealModeBlocked (t1e,
    # decisão registrada: prefixo nao e trava; a sessao prova is_virtual)
    try:
        assert_demo_environment(getattr(client, "environment", None))
        loginid = assert_demo_loginid(getattr(client, "loginid", None))
    except RealModeBlocked:
        state.mark("deriv_demo", "falha", reason="real_bloqueado", now=now)
        raise
    verify = getattr(client, "verify_session", None)
    if not callable(verify):
        # atributos locais não provam conta: sem verificador, nunca ok
        state.mark("deriv_demo", "falha", reason="deriv_sessao_nao_verificada",
                   now=now)
        return "deriv_sessao_nao_verificada"
    try:
        session = verify()
    except RealModeBlocked:
        state.mark("deriv_demo", "falha", reason="real_bloqueado", now=now)
        raise
    except Exception:
        state.mark("deriv_demo", "falha", reason="deriv_sessao_nao_verificada",
                   now=now)
        return "deriv_sessao_nao_verificada"
    if not (isinstance(session, dict)
            and session.get("authenticated") is True
            and session.get("is_virtual") is True
            and session.get("loginid") == loginid):
        state.mark("deriv_demo", "falha", reason="deriv_sessao_invalida",
                   now=now)
        return "deriv_sessao_invalida"
    state.mark("deriv_demo", "ok", proof="conta_demo_vrtc_verificada",
               now=now)
    return "ok"


def _terms_step(state: SetupState, accept, now: int) -> str:
    try:
        accepted = accept()
    except Exception:
        accepted = False
    if accepted is True:
        state.mark("termos_cboe", "ok", proof="termos_aceitos_usuario",
                   now=now)
        return "ok"
    state.mark("termos_cboe", "falha", reason="termos_nao_aceitos",
               now=now)
    return "termos_nao_aceitos"


_CODIGO_RE = re.compile(r"^[a-z0-9_]{1,64}$")


def _backup_step(state: SetupState, verifier, now: int) -> str:
    try:
        ok = verifier()
    except Exception:
        ok = False
    if ok is True:
        state.mark("backup_recovery", "ok",
                   proof="restore_verificado_em_teste", now=now)
        return "ok"
    # codigo especifico do verificador (lote A) so se for codigo puro;
    # texto livre ou tipo errado cai no motivo generico (fail-closed)
    reason = ok if isinstance(ok, str) and _CODIGO_RE.match(ok) \
        else "restore_falhou"
    state.mark("backup_recovery", "falha", reason=reason, now=now)
    return reason


def run_first_use(state: SetupState, *, google=None, deriv=None,
                  terms_accept=None, backup_verifier=None,
                  now: int) -> dict:
    """Roda as etapas com cliente injetado; devolve {etapa: código}.
    RealModeBlocked do passo Deriv propaga (fail-closed) após marcar."""
    if type(now) is not int or now < 0:
        raise ValueError("clock_invalido")
    out: dict[str, str] = {}
    if google is not None:
        out["google"] = _google_step(state, google, now)
    if deriv is not None:
        out["deriv_demo"] = _deriv_step(state, deriv, now)
    if terms_accept is not None:
        out["termos_cboe"] = _terms_step(state, terms_accept, now)
    if backup_verifier is not None:
        out["backup_recovery"] = _backup_step(state, backup_verifier, now)
    return out
