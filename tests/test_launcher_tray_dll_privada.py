"""Tray usa DLLs privadas com ABI configurada em win_api.configure_tray."""
import ctypes
from ctypes import wintypes
from pathlib import Path

from engine.launcher import win_api

RAIZ = Path(__file__).resolve().parents[1]


class _F:
    restype = 'orig'
    argtypes = None


class _Lib:
    def __init__(self):
        self.fns = {}

    def __getattr__(self, n):
        return self.fns.setdefault(n, _F())


class _WC(ctypes.Structure):
    _fields_ = [('a', ctypes.c_int)]


class _ND(ctypes.Structure):
    _fields_ = [('b', ctypes.c_int)]


def test_configure_tray_cobre_o_que_o_tray_chama():
    u, sh = _Lib(), _Lib()
    win_api.configure_tray(u, sh, _WC, _ND)
    # DefWindowProcW com resultado de ponteiro (LRESULT), nao int de 32 bits
    assert u.fns['DefWindowProcW'].restype is ctypes.c_ssize_t
    assert u.fns['DefWindowProcW'].argtypes[0] is wintypes.HWND
    assert u.fns['CreateWindowExW'].restype is wintypes.HWND
    assert sh.fns['Shell_NotifyIconW'].restype is wintypes.BOOL
    chamadas = set(__import__('re').findall(
        r'u32\.(\w+)\(', (RAIZ / 'engine/launcher/win_tray.py').read_text(encoding='utf-8')))
    assert chamadas - set(u.fns) == set()


def test_win_tray_nao_usa_windll_compartilhado():
    src = (RAIZ / 'engine/launcher/win_tray.py').read_text(encoding='utf-8')
    assert 'ctypes.windll' not in src
