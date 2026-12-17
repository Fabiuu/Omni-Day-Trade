"""Exportar/Importar configuracao (setup + engrenagem).

Arquivo unico JSON para migrar para um PC novo:
- preferencias (nao-secretas) vao em claro e a senha e OPCIONAL;
- segredos do cofre SO vao com senha definida pelo usuario no momento
  do export, cifrados com AES-256-GCM (AEAD, `cryptography`, mesma
  biblioteca do backup) e chave derivada por scrypt (mesmos parametros
  do backup). NUNCA segredo em claro no arquivo, log ou excecao: as
  mensagens sao so codigos [a-z0-9_].
- importar com senha errada ou arquivo adulterado falha FECHADO
  (tag GCM nao confere): nada e devolvido, nada e gravado pelo chamador.
"""
from __future__ import annotations

import base64
import json
import os
import re

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

SCHEMA = "omnidayt.config_export.v1"
MIN_SENHA_CHARS = 12
MAX_ARQUIVO_BYTES = 1_000_000
MAX_SEGREDOS = 64
MAX_SEGREDO_CHARS = 16_384
_NOME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
# Mesmos parametros do backup (engine/ops/backup.py).
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2 ** 15, 8, 1
_AAD = SCHEMA.encode("ascii")


class ExportImportError(ValueError):
    """Erro com codigo publico; nunca carrega segredo nem senha."""


def _chave(senha: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(
        senha.encode("utf-8"))


def _validar_prefs(prefs) -> dict:
    if not isinstance(prefs, dict):
        raise ExportImportError("preferencias_invalidas")
    limpas = {}
    for chave, valor in prefs.items():
        if not isinstance(chave, str) or not _NOME_RE.match(
                chave.replace("_", "-")):
            raise ExportImportError("preferencias_invalidas")
        if not isinstance(valor, (str, int, float, bool)) or (
                isinstance(valor, str) and len(valor) > 1024):
            raise ExportImportError("preferencias_invalidas")
        limpas[chave] = valor
    return limpas


def _validar_segredos(segredos) -> dict:
    if not isinstance(segredos, dict) or len(segredos) > MAX_SEGREDOS:
        raise ExportImportError("segredos_invalidos")
    limpos = {}
    for nome, valor in segredos.items():
        if (not isinstance(nome, str) or not _NOME_RE.match(nome)
                or not isinstance(valor, str)
                or not 1 <= len(valor) <= MAX_SEGREDO_CHARS):
            raise ExportImportError("segredos_invalidos")
        limpos[nome] = valor
    return limpos


def exportar(prefs: dict, segredos: dict | None = None,
             senha: str | None = None) -> bytes:
    """Monta o arquivo. Com segredos, senha >= MIN_SENHA_CHARS e
    obrigatoria; sem segredos, senha e opcional e ignorada."""
    envelope: dict = {
        "schema": SCHEMA,
        "preferencias": _validar_prefs(prefs),
        "cofre": None,
    }
    if segredos:
        limpos = _validar_segredos(segredos)
        if not isinstance(senha, str) or len(senha) < MIN_SENHA_CHARS:
            raise ExportImportError("senha_obrigatoria_para_cofre")
        salt = os.urandom(16)
        nonce = os.urandom(12)
        claro = json.dumps({"segredos": limpos},
                           ensure_ascii=True).encode("utf-8")
        ct = AESGCM(_chave(senha, salt, _SCRYPT_N, _SCRYPT_R,
                           _SCRYPT_P)).encrypt(nonce, claro, _AAD)
        envelope["cofre"] = {
            "kdf": "scrypt",
            "n": _SCRYPT_N, "r": _SCRYPT_R, "p": _SCRYPT_P,
            "salt_b64": base64.b64encode(salt).decode("ascii"),
            "nonce_b64": base64.b64encode(nonce).decode("ascii"),
            "ct_b64": base64.b64encode(ct).decode("ascii"),
            "quantidade": len(limpos),
        }
    return json.dumps(envelope, ensure_ascii=True,
                      indent=1).encode("utf-8")


def importar(arquivo: bytes, senha: str | None = None) -> tuple[dict, dict]:
    """Le o arquivo e devolve (preferencias, segredos).

    Fail-closed: schema errado, tamanho fora do limite, senha ausente/
    errada ou adulteracao levantam ExportImportError sem devolver nada.
    """
    if not isinstance(arquivo, (bytes, bytearray)) or not (
            1 <= len(arquivo) <= MAX_ARQUIVO_BYTES):
        raise ExportImportError("arquivo_invalido")
    try:
        envelope = json.loads(bytes(arquivo).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ExportImportError("arquivo_invalido") from None
    if not isinstance(envelope, dict) or envelope.get("schema") != SCHEMA:
        raise ExportImportError("arquivo_invalido")
    prefs = _validar_prefs(envelope.get("preferencias"))
    cofre = envelope.get("cofre")
    if cofre is None:
        return prefs, {}
    if not isinstance(cofre, dict) or cofre.get("kdf") != "scrypt":
        raise ExportImportError("arquivo_invalido")
    if not isinstance(senha, str) or len(senha) < MIN_SENHA_CHARS:
        raise ExportImportError("senha_obrigatoria_para_cofre")
    try:
        n, r, p = cofre["n"], cofre["r"], cofre["p"]
        # Parametros vem do arquivo: limitar antes de derivar (DoS).
        if not (isinstance(n, int) and 2 ** 10 <= n <= 2 ** 20
                and n & (n - 1) == 0
                and isinstance(r, int) and 1 <= r <= 32
                and isinstance(p, int) and 1 <= p <= 16):
            raise ExportImportError("arquivo_invalido")
        salt = base64.b64decode(cofre["salt_b64"], validate=True)
        nonce = base64.b64decode(cofre["nonce_b64"], validate=True)
        ct = base64.b64decode(cofre["ct_b64"], validate=True)
    except ExportImportError:
        raise
    except Exception:
        raise ExportImportError("arquivo_invalido") from None
    if len(salt) != 16 or len(nonce) != 12 or not ct:
        raise ExportImportError("arquivo_invalido")
    try:
        claro = AESGCM(_chave(senha, salt, n, r, p)).decrypt(
            nonce, ct, _AAD)
    except InvalidTag:
        raise ExportImportError(
            "senha_incorreta_ou_arquivo_corrompido") from None
    try:
        dados = json.loads(claro.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ExportImportError("arquivo_invalido") from None
    segredos = _validar_segredos(
        dados.get("segredos") if isinstance(dados, dict) else None)
    return prefs, segredos
