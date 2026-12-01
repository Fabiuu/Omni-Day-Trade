"""Portable ABI binding tests with fake DLLs. Not Windows UI verification."""
import ctypes
from ctypes import wintypes as w
from types import SimpleNamespace
from engine.launcher.win_api import configure_kernel, configure_tray


class DLL:
    def __init__(self):
        self.functions = {}
    def __getattr__(self, name):
        return self.functions.setdefault(name, SimpleNamespace())


def test_kernel_handle_prototypes_are_pointer_sized():
    k = DLL()
    configure_kernel(k)
    assert k.OpenProcess.restype is w.HANDLE
    assert k.GetCurrentProcess.restype is w.HANDLE
    assert k.GetModuleHandleW.restype is w.HMODULE
    assert k.GetExitCodeProcess.argtypes == [w.HANDLE, ctypes.POINTER(w.DWORD)]
    assert k.CloseHandle.argtypes == [w.HANDLE]
    assert k.SetPriorityClass.argtypes == [w.HANDLE, w.DWORD]


def test_tray_handle_prototypes_are_pointer_sized():
    u, sh = DLL(), DLL()
    class WC(ctypes.Structure):
        _fields_ = [('x', ctypes.c_int)]
    class ND(ctypes.Structure):
        _fields_ = [('x', ctypes.c_int)]
    configure_tray(u, sh, WC, ND)
    assert u.CreateWindowExW.restype is w.HWND
    assert u.CreatePopupMenu.restype is w.HMENU
    assert u.LoadIconW.restype is w.HICON
    assert u.DispatchMessageW.restype is ctypes.c_ssize_t
    assert u.AppendMenuW.argtypes[0] is w.HMENU
    assert u.AppendMenuW.argtypes[2] is ctypes.c_size_t
    assert sh.Shell_NotifyIconW.argtypes == [w.DWORD, ctypes.POINTER(ND)]
