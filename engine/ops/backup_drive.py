"""Upload do backup criptografado para o Google Drive via API.

Decisao (canal do usuario): o destino e o Google Drive via API (nao ha
Drive sincronizado na PC). O backup local continua: o .enc e gravado
em disco e DEPOIS enviado ao Drive (best-effort). Uma falha de rede ou
a falta das credenciais OAuth NUNCA derruba o backup local.

Autorizacao OAuth: o usuario cria o client_secret e roda
engine/application/drive_oauth.py UMA vez no PC dele (passo a passo no
LEIA-ME). Ate la, upload_para_drive retorna {"sent": False,
"drive": "oauth_pendente"} e o backup local segue intacto.

Este modulo importa o googleapiclient LAZY (so dentro de
upload_para_drive): o pacote so precisa estar instalado na PC que sobe
o backup; os testes simulam o cliente sem rede.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

# Escopo minimo: criar e ler so os arquivos que o app cria no Drive.
SCOPES = ["https://www.googleapis.com/auth/drive.file"]
PASTA_PADRAO = "OmniDayTrade-backups"


class _DriveIndisponivel(Exception):
    """googleapiclient ausente ou credenciais OAuth pendentes."""


def _carregar_servico(_credentials_path, _token_path):
    """Constroi o servico Drive com o token OAuth do cofre do Windows.

    O token e lido do Credential Manager (alvo OmniDayTrade/DriveToken),
    NUNCA de arquivo. Levanta _DriveIndisponivel quando o pacote nao
    esta instalado ou o token ainda nao foi autorizado.
    """
    from engine.application import drive_oauth
    from engine.application import windows_credential as _cred
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build
    except Exception as exc:  # pacote ausente
        raise _DriveIndisponivel(f"googleapiclient ausente: {exc}") from exc

    try:
        token_json = _cred.ler_credencial(drive_oauth.ALVO_TOKEN)
    except RuntimeError as exc:
        raise _DriveIndisponivel(f"cofre indisponivel: {exc}") from exc
    if not token_json:
        raise _DriveIndisponivel("token OAuth ausente (rodar drive_oauth)")
    import json as _json
    creds = Credentials.from_authorized_user_info(
        _json.loads(token_json), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as exc:
                raise _DriveIndisponivel(f"refresh falhou: {exc}") from exc
            _cred.gravar_credencial(
                drive_oauth.ALVO_TOKEN, drive_oauth._USUARIO,
                creds.to_json())
        else:
            raise _DriveIndisponivel("token invalido (rodar drive_oauth)")
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _pasta_id(service, nome: str) -> str:
    """Id da pasta do backup (cria se nao existir)."""
    q = (f"name = '{nome}' and mimeType = 'application/vnd.google-apps.folder' "
         "and trashed = false")
    res = service.files().list(q=q, spaces="drive",
                               fields="files(id, name)").execute()
    files = res.get("files", [])
    if files:
        return files[0]["id"]
    meta = {"name": nome,
            "mimeType": "application/vnd.google-apps.folder"}
    pasta = service.files().create(body=meta, fields="id").execute()
    return pasta["id"]


def _upload(service, caminho: Path, pasta_id: str) -> str:
    try:
        from googleapiclient.http import MediaFileUpload
    except ImportError as exc:
        raise _DriveIndisponivel(f"googleapiclient ausente: {exc}") from exc
    meta = {"name": caminho.name, "parents": [pasta_id]}
    media = MediaFileUpload(str(caminho), resumable=True)
    arq = service.files().create(body=meta, media_body=media,
                                 fields="id").execute()
    return arq["id"]


def upload_para_drive(enc_path, man_path, *, credentials_path, token_path,
                      folder_name: str = PASTA_PADRAO) -> dict:
    """Sobe o .enc (e o .manifest.json) para a pasta do Drive.

    Retorna {"sent": bool, "drive": str, "drive_file_id"?: str,
             "detail"?: str}. NUNCA levanta para o chamador: qualquer
    falha vira {"sent": False, ...} e o backup local permanece.
    """
    enc_path = Path(enc_path)
    man_path = Path(man_path)
    if not enc_path.is_file():
        return {"sent": False, "drive": "enc_ausente"}
    try:
        service = _carregar_servico(credentials_path, token_path)
        pasta_id = _pasta_id(service, folder_name)
        fid = _upload(service, enc_path, pasta_id)
        mid = None
        if man_path.is_file():
            mid = _upload(service, man_path, pasta_id)
        out = {"sent": True, "drive": "ok", "drive_file_id": fid}
        if mid:
            out["drive_manifest_id"] = mid
        return out
    except _DriveIndisponivel as exc:
        return {"sent": False, "drive": "oauth_pendente", "detail": str(exc)}
    except Exception as exc:  # rede, cota, permissao etc.
        return {"sent": False, "drive": "erro",
                "detail": f"{type(exc).__name__}: {exc}"}
