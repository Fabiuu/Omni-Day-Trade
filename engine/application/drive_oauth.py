"""Autorizacao OAuth do Google Drive (backup criptografado).

Decisao (canal do usuario): o backup vai para o Google Drive via API.
O client_secret e o token OAuth do usuario sao SEGREDOS: ficam no
Credential Manager do Windows (alvos proprios), NUNCA em arquivo, log
ou backup. O usuario cola o client_secret na Configuracao Inicial uma
vez e clica em Conectar: este modulo abre o consent screen e grava o
token no cofre.

Passo a passo para o usuario (LEIA-ME / docs/CONFIG-DRIVE-OAUTH.md):
  1. No Google Cloud Console, criar um projeto e ativar a Drive API.
  2. Em "Tela de permissao OAuth", configurar como app externo/teste.
  3. Em "Credenciais", criar um "ID do cliente OAuth" do tipo
     "App para computador" e copiar o JSON (client_id/client_secret).
  4. Na Configuracao Inicial (card Google), colar o JSON e Conectar.

O escopo pedido e o minimo (drive.file). O token NUNCA vai para log.
"""
from __future__ import annotations

import json

from engine.application import windows_credential as _cred

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
# Alvos do Credential Manager (o token/client_secret NUNCA vao a arquivo).
ALVO_TOKEN = "OmniDayTrade/DriveToken"
ALVO_CLIENT = "OmniDayTrade/DriveClientSecret"
_USUARIO = "omnidaytrade"
ALVO_TOKEN = "OmniDayTrade/DriveToken"
ALVO_CLIENT = "OmniDayTrade/DriveClientSecret"
_USUARIO = "omni"


class _OAuthIndisponivel(Exception):
    """google-auth-oauthlib ausente ou client_secret nao gravado."""


def gravar_client_secret(conteudo_json: str) -> None:
    """Grava o client_secret (JSON do Google) no cofre do Windows."""
    dados = json.loads(conteudo_json)  # valida o JSON antes de gravar
    if "installed" not in dados and "web" not in dados:
        raise ValueError("client_secret invalido")
    _cred.gravar_credencial(ALVO_CLIENT, _USUARIO, conteudo_json)


def tem_client_secret() -> bool:
    try:
        return _cred.ler_credencial(ALVO_CLIENT) is not None
    except RuntimeError:
        return False


def tem_token() -> bool:
    try:
        return _cred.ler_credencial(ALVO_TOKEN) is not None
    except RuntimeError:
        return False


def autorizar_drive() -> dict:
    """Abre o consent screen e grava o token OAuth no cofre.

    Retorna {"ok": bool, "detail"?: str}. NUNCA levanta para o
    chamador; uma falha vira {"ok": False, "detail": ...}.
    """
    try:
        client_json = _cred.ler_credencial(ALVO_CLIENT)
    except RuntimeError:
        return {"ok": False, "detail": "credential_manager_indisponivel"}
    if not client_json:
        return {"ok": False,
                "detail": "client_secret nao gravado (colar na Config)"}
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except Exception as exc:
        return {"ok": False,
                "detail": f"google-auth-oauthlib ausente: {exc}"}
    try:
        dados = json.loads(client_json)
        flow = InstalledAppFlow.from_client_config(dados, SCOPES)
        creds = flow.run_local_server(port=0)
        _cred.gravar_credencial(ALVO_TOKEN, _USUARIO, creds.to_json())
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
