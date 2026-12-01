"""PIN do launcher no cofre do Windows (DPAPI, escopo CurrentUser).

v22x37zz28s (decisão registrada): o PIN do boot vem de um blob DPAPI fora do
repo. Nada de PIN em arquivo texto, log, argv deste modulo ou env persistida.
Falha ao ler = PinDpapiFalhou (o launcher para em revisao manual, sem outro
caminho). Este modulo NUNCA imprime o PIN; mensagens so levam codigos fixos.

Uso da migracao (rodada PELO o dono/Driver na conta da tarefa, nunca pelo
agente):
  python scripts/pin_dpapi.py migra --texto ARQ --blob BLOB --backup BKP
        [--padrao REGEX]
  python scripts/pin_dpapi.py remove-texto --texto ARQ --blob BLOB
        --confirmo-pos-soak-e-prova [--padrao REGEX]
  python scripts/pin_dpapi.py rollback --texto ARQ --backup BKP
"""
import base64
import hashlib
import json
import os
import re
import sys
from pathlib import Path

MARCADOR = '<PIN_NO_DPAPI>'


class PinDpapiFalhou(Exception):
    """Codigo fixo em args[0]; NUNCA carrega o PIN nem texto de arquivo."""


def _protect_win(data):
    if sys.platform != 'win32':
        raise PinDpapiFalhou('dpapi_so_windows')
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD),
                    ('pbData', ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    entrada = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    saida = BLOB()
    # flags 0 = escopo CurrentUser (sem CRYPTPROTECT_LOCAL_MACHINE)
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(entrada), None, None, None, None, 0, ctypes.byref(saida))
    if not ok:
        raise PinDpapiFalhou('dpapi_protect_falhou')
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(saida.pbData)


def _unprotect_win(blob):
    if sys.platform != 'win32':
        raise PinDpapiFalhou('dpapi_so_windows')
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD),
                    ('pbData', ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(blob, len(blob))
    entrada = BLOB(len(blob), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    saida = BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(entrada), None, None, None, None, 0, ctypes.byref(saida))
    if not ok:
        raise PinDpapiFalhou('dpapi_unprotect_falhou')
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(saida.pbData)


def le_pin_dpapi(blob_path, *, unprotect=None):
    """Le o PIN do blob. Qualquer falha = PinDpapiFalhou (sem detalhe)."""
    unprotect = unprotect or _unprotect_win
    try:
        blob = Path(blob_path).read_bytes()
    except OSError:
        raise PinDpapiFalhou('blob_ilegivel') from None
    try:
        pin = unprotect(blob).decode('utf-8').strip()
    except PinDpapiFalhou:
        raise
    except Exception:
        raise PinDpapiFalhou('dpapi_leitura_falhou') from None
    if not pin:
        raise PinDpapiFalhou('pin_vazio')
    return pin


def _extrai_pin(texto, padrao):
    if padrao:
        m = re.search(padrao, texto)
        if m is None or m.lastindex != 1:
            raise PinDpapiFalhou('padrao_sem_grupo')
        return m.group(1)
    return texto.strip()


def migra(texto_path, blob_path, backup_path, *, padrao=None,
          protect=None, unprotect=None, valida=None):
    """Passos 1-4 do procedimento: backup CIFRADO do texto, blob DPAPI do
    PIN, releitura comparada em memoria. NAO altera o arquivo texto."""
    protect = protect or _protect_win
    unprotect = unprotect or _unprotect_win
    if valida is None:
        from engine.ops.demo_guard import assert_demo_loginid as valida
    texto_p = Path(texto_path)
    try:
        original = texto_p.read_bytes()
    except OSError:
        raise PinDpapiFalhou('texto_ilegivel') from None
    pin = _extrai_pin(original.decode('utf-8'), padrao)
    try:
        valida(pin)
    except Exception:
        raise PinDpapiFalhou('pin_nao_demo') from None
    for destino in (blob_path, backup_path):
        if Path(destino).exists():
            raise PinDpapiFalhou('destino_ja_existe')
    # backup: payload com os bytes ORIGINAIS e o sha256 DENTRO do cifrado
    # (o hash fora do cifrado permitiria forca bruta de um PIN curto).
    payload = json.dumps({
        'sha256': hashlib.sha256(original).hexdigest(),
        'b64': base64.b64encode(original).decode('ascii')}).encode('utf-8')
    bkp = protect(payload)
    blob = protect(pin.encode('utf-8'))
    if unprotect(blob).decode('utf-8') != pin:
        raise PinDpapiFalhou('releitura_diferente')
    if json.loads(unprotect(bkp).decode('utf-8'))['b64'] != \
            base64.b64encode(original).decode('ascii'):
        raise PinDpapiFalhou('backup_releitura_diferente')
    Path(backup_path).write_bytes(bkp)
    Path(blob_path).write_bytes(blob)
    return 'migrado'


def remove_texto(texto_path, blob_path, *, padrao=None, confirmo=False,
                 unprotect=None):
    """Passo 5 (so apos fim do soak E prova do launcher lendo o blob):
    troca o PIN no texto pelo marcador. Exige confirmacao explicita e que o
    blob abra e seja IGUAL ao PIN ainda presente no texto."""
    if confirmo is not True:
        raise PinDpapiFalhou('sem_confirmacao')
    unprotect = unprotect or _unprotect_win
    pin_blob = le_pin_dpapi(blob_path, unprotect=unprotect)
    texto_p = Path(texto_path)
    try:
        texto = texto_p.read_text(encoding='utf-8')
    except OSError:
        raise PinDpapiFalhou('texto_ilegivel') from None
    pin_texto = _extrai_pin(texto, padrao)
    if pin_texto != pin_blob:
        raise PinDpapiFalhou('blob_diferente_do_texto')
    novo = texto.replace(pin_texto, MARCADOR) if padrao else MARCADOR
    texto_p.write_text(novo, encoding='utf-8')
    return 'removido'


def rollback(texto_path, backup_path, *, unprotect=None):
    """Restaura o texto do backup cifrado conferindo o sha256 do original."""
    unprotect = unprotect or _unprotect_win
    try:
        payload = json.loads(unprotect(Path(backup_path).read_bytes())
                             .decode('utf-8'))
        original = base64.b64decode(payload['b64'])
    except PinDpapiFalhou:
        raise
    except Exception:
        raise PinDpapiFalhou('backup_ilegivel') from None
    if hashlib.sha256(original).hexdigest() != payload.get('sha256'):
        raise PinDpapiFalhou('backup_hash_diferente')
    Path(texto_path).write_bytes(original)
    return 'restaurado'


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(description='Migracao do PIN para DPAPI')
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('migra')
    a.add_argument('--texto', required=True)
    a.add_argument('--blob', required=True)
    a.add_argument('--backup', required=True)
    a.add_argument('--padrao')
    b = sub.add_parser('remove-texto')
    b.add_argument('--texto', required=True)
    b.add_argument('--blob', required=True)
    b.add_argument('--padrao')
    b.add_argument('--confirmo-pos-soak-e-prova', action='store_true')
    c = sub.add_parser('rollback')
    c.add_argument('--texto', required=True)
    c.add_argument('--backup', required=True)
    args = p.parse_args(argv)
    try:
        if args.cmd == 'migra':
            r = migra(args.texto, args.blob, args.backup, padrao=args.padrao)
        elif args.cmd == 'remove-texto':
            r = remove_texto(args.texto, args.blob, padrao=args.padrao,
                             confirmo=args.confirmo_pos_soak_e_prova)
        else:
            r = rollback(args.texto, args.backup)
    except PinDpapiFalhou as exc:
        print(json.dumps({'pin_dpapi': 'falhou',
                          'codigo': str(exc.args[0] if exc.args else '')}))
        return 1
    print(json.dumps({'pin_dpapi': r}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
