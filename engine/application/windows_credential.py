"""v22x351 (Driver 23/11 achado 2): Credential Manager do Windows via
ctypes PURO (stdlib) - o token Deriv DEMO do dono fica SO no
Credential Manager do usuario, NUNCA em arquivo, .env, log ou linha
de comando.

- gravar_credencial(alvo, usuario, segredo): CredWriteW (CRED_PERSIST_
  LOCAL_MACHINE = persiste entre logons deste usuario nesta maquina).
- ler_credencial(alvo): CredReadW -> str ou None (ausente).
- apagar_credencial(alvo): CredDeleteW; ausente = False (idempotente
  no chamador).

Fora do Windows: cada funcao levanta RuntimeError honesto - o chamador
responde 503 e NUNCA faz fallback para arquivo. O segredo NUNCA entra
em excecao, repr ou mensagem de erro.
"""
import ctypes
from ctypes import wintypes

CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168


class _FILETIME(ctypes.Structure):
    _fields_ = [('dwLowDateTime', wintypes.DWORD),
                ('dwHighDateTime', wintypes.DWORD)]


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [('Flags', wintypes.DWORD),
                ('Type', wintypes.DWORD),
                ('TargetName', wintypes.LPWSTR),
                ('Comment', wintypes.LPWSTR),
                ('LastWritten', _FILETIME),
                ('CredentialBlobSize', wintypes.DWORD),
                ('CredentialBlob', ctypes.POINTER(ctypes.c_char)),
                ('Persist', wintypes.DWORD),
                ('AttributeCount', wintypes.DWORD),
                ('Attributes', ctypes.c_void_p),
                ('TargetAlias', wintypes.LPWSTR),
                ('UserName', wintypes.LPWSTR)]


_PCREDENTIALW = ctypes.POINTER(_CREDENTIALW)


def _advapi32():
    import sys
    if sys.platform != 'win32':
        raise RuntimeError('credential_manager_windows_only')
    adv = ctypes.windll.advapi32
    adv.CredWriteW.argtypes = [_PCREDENTIALW, wintypes.DWORD]
    adv.CredWriteW.restype = wintypes.BOOL
    adv.CredReadW.argtypes = [wintypes.LPWSTR, wintypes.DWORD,
                              wintypes.DWORD,
                              ctypes.POINTER(_PCREDENTIALW)]
    adv.CredReadW.restype = wintypes.BOOL
    adv.CredDeleteW.argtypes = [wintypes.LPWSTR, wintypes.DWORD,
                                wintypes.DWORD]
    adv.CredDeleteW.restype = wintypes.BOOL
    adv.CredFree.argtypes = [ctypes.c_void_p]
    adv.CredFree.restype = None
    return adv


def gravar_credencial(alvo, usuario, segredo):
    """Grava segredo generico. Retorna True; falha = RuntimeError
    (mensagem NUNCA contem o segredo)."""
    adv = _advapi32()
    blob = segredo.encode('utf-16-le')
    buf = ctypes.create_string_buffer(blob, len(blob))
    cred = _CREDENTIALW()
    cred.Flags = 0
    cred.Type = CRED_TYPE_GENERIC
    cred.TargetName = alvo
    cred.Comment = 'Omni Day Trade (DEMO)'
    cred.LastWritten = _FILETIME(0, 0)
    cred.CredentialBlobSize = len(blob)
    cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))
    cred.Persist = CRED_PERSIST_LOCAL_MACHINE
    cred.AttributeCount = 0
    cred.Attributes = None
    cred.TargetAlias = None
    cred.UserName = usuario
    if not adv.CredWriteW(ctypes.byref(cred), 0):
        raise RuntimeError('cred_write_failed_%d' % ctypes.GetLastError())
    return True


def ler_credencial(alvo):
    """Le o segredo. None quando ausente; RuntimeError em outra falha."""
    adv = _advapi32()
    pcred = _PCREDENTIALW()
    if not adv.CredReadW(alvo, CRED_TYPE_GENERIC, 0,
                         ctypes.byref(pcred)):
        erro = ctypes.GetLastError()
        if erro == ERROR_NOT_FOUND:
            return None
        raise RuntimeError('cred_read_failed_%d' % erro)
    try:
        cred = pcred.contents
        n = cred.CredentialBlobSize
        bruto = ctypes.string_at(
            ctypes.cast(cred.CredentialBlob, ctypes.c_void_p), n)
        return bruto.decode('utf-16-le')
    finally:
        adv.CredFree(ctypes.cast(pcred, ctypes.c_void_p))


def apagar_credencial(alvo):
    """Remove. True = removido; False = ja ausente; RuntimeError =
    outra falha."""
    adv = _advapi32()
    if not adv.CredDeleteW(alvo, CRED_TYPE_GENERIC, 0):
        erro = ctypes.GetLastError()
        if erro == ERROR_NOT_FOUND:
            return False
        raise RuntimeError('cred_delete_failed_%d' % erro)
    return True
