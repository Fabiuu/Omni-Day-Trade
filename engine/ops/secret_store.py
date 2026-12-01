"""Armazenamento de segredos por usuário do Windows via DPAPI (primeiro uso).

Frente do dono (via main agent 2026-11-07): backend offline do
"primeiro uso", sem UI. Segredos (chaves, chave de recuperação do backup)
ficam protegidos pela conta do usuário do Windows (CryptProtectData,
escopo CurrentUser): só o MESMO usuário logado decifra.

Fallback FAIL-CLOSED: sem DPAPI (não-Windows) o store levanta
SecretStoreUnavailable e NADA é gravado em claro — nunca cair para
arquivo texto. Nenhum segredo aparece em log, exceção ou retorno de erro:
as mensagens são só códigos [a-z0-9_].

Cada segredo vira um arquivo <nome>.dpapi (blob cifrado) no diretório do
store, escrito tmp único O_EXCL + replace. O valor em claro só existe na
memória do chamador.
"""
from __future__ import annotations

import base64
import os
import re
import sys
from pathlib import Path

from engine.ops.durable_json import unlink_durable, write_bytes_durable
from engine.ops.linkguard import is_link

SCHEMA = "omnidayt.secret_store.v1"
MAX_SECRET_BYTES = 4096
MAX_NAME_CHARS = 48
_NAME_RE = re.compile(r"^[a-z0-9_]{1,48}$")
_ENTROPY = b"omnidayt.secret_store.v1"  # não é senha: só amarra o blob ao app


class SecretStoreUnavailable(RuntimeError):
    """DPAPI indisponível nesta plataforma: fail-closed, nada em claro."""

    def __init__(self) -> None:
        super().__init__("dpapi_indisponivel")


def _dpapi_protect(data: bytes) -> bytes:
    """CryptProtectData (CurrentUser). Só chamado no Windows."""
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    blob_in = DATA_BLOB(len(data), ctypes.cast(
        ctypes.create_string_buffer(data, len(data)),
        ctypes.POINTER(ctypes.c_char)))
    entropy = DATA_BLOB(len(_ENTROPY), ctypes.cast(
        ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY)),
        ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    if not crypt32.CryptProtectData(ctypes.byref(blob_in), None,
                                    ctypes.byref(entropy), None, None, 0,
                                    ctypes.byref(blob_out)):
        raise SecretStoreUnavailable()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(blob: bytes) -> bytes:
    """CryptUnprotectData (CurrentUser). Só o mesmo usuário decifra."""
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    blob_in = DATA_BLOB(len(blob), ctypes.cast(
        ctypes.create_string_buffer(blob, len(blob)),
        ctypes.POINTER(ctypes.c_char)))
    entropy = DATA_BLOB(len(_ENTROPY), ctypes.cast(
        ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY)),
        ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(blob_in), None,
                                      ctypes.byref(entropy), None, None, 0,
                                      ctypes.byref(blob_out)):
        raise ValueError("decifragem_dpapi_falhou")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


class SecretStore:
    """Store de segredos DPAPI por usuário do Windows.

    protect/unprotect são injetáveis SOMENTE para testes (sem segredos
    reais); em produção nenhum backend alternativo é aceito — sem DPAPI,
    SecretStoreUnavailable e nada é gravado."""

    def __init__(self, directory, *, protect=None, unprotect=None):
        self.dir = Path(directory)
        if protect is None or unprotect is None:
            if sys.platform != "win32":
                raise SecretStoreUnavailable()
            protect, unprotect = _dpapi_protect, _dpapi_unprotect
        self._protect = protect
        self._unprotect = unprotect
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, name: str) -> Path:
        if not _NAME_RE.match(name or ""):
            raise ValueError("nome_invalido")
        return self.dir / f"{name}.dpapi"

    def store(self, name: str, value: str) -> None:
        """Cifra e grava. O valor nunca é logado nem aparece em erro."""
        path = self._path(name)
        data = value.encode("utf-8")
        if not data or len(data) > MAX_SECRET_BYTES:
            raise ValueError("segredo_fora_dos_limites")
        blob = self._protect(data)
        # tmp único por escrita, fsync, replace e fsync do dir (durable_json).
        # Corrige duplo close do fd (o fdopen já fecha) e colisão do nome
        # pid+id(self) entre threads.
        write_bytes_durable(path, blob)

    def load(self, name: str) -> str | None:
        """Decifra; None se não existe; ValueError se o blob não decifra."""
        path = self._path(name)
        if not path.exists():
            return None
        if is_link(path) or is_link(path.parent):
            raise ValueError("store_symlink_recusado")
        blob = path.read_bytes()
        if not blob or len(blob) > 64 * 1024:
            raise ValueError("blob_invalido")
        return self._unprotect(blob).decode("utf-8")

    def delete(self, name: str) -> bool:
        return unlink_durable(self._path(name))

    def names(self) -> list[str]:
        """Só os NOMES (nunca valores) — seguro para status/log."""
        return sorted(p.name[:-len(".dpapi")]
                      for p in self.dir.glob("*.dpapi")
                      if _NAME_RE.match(p.name[:-len(".dpapi")]))

    def store_recovery_key(self, name: str) -> str:
        """Gera chave de recuperação do backup e guarda cifrada. A chave
        NUNCA é exibida nem retornada: sai daqui só cifrada (DPAPI) ou
        entregue pelo fluxo de recuperação dentro do app. Devolve apenas
        uma etiqueta pública (b64 curto do nome) para a UI referenciar."""
        path = self._path(name)
        if path.exists():
            raise ValueError("chave_ja_existe")
        self.store(name, base64.b64encode(os.urandom(32)).decode("ascii"))
        return f"recovery:{name}"
