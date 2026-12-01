"""ctypes ABI declarations, testable without loading any Windows DLL."""
import ctypes
from ctypes import wintypes as w


def _bind(lib, name, result, args):
    fn = getattr(lib, name)
    fn.restype = result
    fn.argtypes = args


_KERNEL32 = None


def kernel32():
    """kernel32 PRIVADO com a ABI correta (HANDLE do tamanho de ponteiro).
    Nao usa ctypes.windll.kernel32: aquele objeto e compartilhado e outros
    modulos (news_runtime, aceite) mudam restype/argtypes dele, o que fazia
    SetPriorityClass levantar ArgumentError no worker do launcher."""
    global _KERNEL32
    if _KERNEL32 is None:
        k = ctypes.WinDLL('kernel32', use_last_error=True)
        configure_kernel(k)
        _KERNEL32 = k
    return _KERNEL32


_TRAY = None


def tray_dlls(window_class, notify_data):
    """(user32, kernel32, shell32) PRIVADOS para o tray, com a ABI configurada
    (configure_tray). Nunca ctypes.windll: objeto compartilhado."""
    global _TRAY
    if _TRAY is None:
        u = ctypes.WinDLL('user32', use_last_error=True)
        sh = ctypes.WinDLL('shell32', use_last_error=True)
        configure_tray(u, sh, window_class, notify_data)
        _TRAY = (u, kernel32(), sh)
    return _TRAY


def configure_kernel(k):
    _bind(k, 'OpenProcess', w.HANDLE, [w.DWORD, w.BOOL, w.DWORD])
    _bind(k, 'GetExitCodeProcess', w.BOOL, [w.HANDLE, ctypes.POINTER(w.DWORD)])
    _bind(k, 'CloseHandle', w.BOOL, [w.HANDLE])
    _bind(k, 'GetLastError', w.DWORD, [])
    _bind(k, 'GetModuleHandleW', w.HMODULE, [w.LPCWSTR])
    _bind(k, 'GetCurrentProcess', w.HANDLE, [])
    _bind(k, 'SetPriorityClass', w.BOOL, [w.HANDLE, w.DWORD])


def configure_tray(u, sh, window_class, notify_data):
    _bind(u, 'DefWindowProcW', ctypes.c_ssize_t, [w.HWND, w.UINT, w.WPARAM, w.LPARAM])
    _bind(u, 'RegisterClassW', w.WORD, [ctypes.POINTER(window_class)])
    _bind(u, 'UnregisterClassW', w.BOOL, [w.LPCWSTR, w.HINSTANCE])
    _bind(u, 'CreateWindowExW', w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
          ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
          w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID])
    _bind(u, 'DestroyWindow', w.BOOL, [w.HWND])
    _bind(u, 'LoadIconW', w.HICON, [w.HINSTANCE, w.LPVOID])
    _bind(u, 'CreatePopupMenu', w.HMENU, [])
    _bind(u, 'AppendMenuW', w.BOOL, [w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR])
    _bind(u, 'GetCursorPos', w.BOOL, [ctypes.POINTER(w.POINT)])
    _bind(u, 'SetForegroundWindow', w.BOOL, [w.HWND])
    _bind(u, 'TrackPopupMenu', w.BOOL, [w.HMENU, w.UINT, ctypes.c_int,
          ctypes.c_int, ctypes.c_int, w.HWND, ctypes.POINTER(w.RECT)])
    _bind(u, 'DestroyMenu', w.BOOL, [w.HMENU])
    _bind(u, 'PostQuitMessage', None, [ctypes.c_int])
    _bind(u, 'GetMessageW', w.BOOL, [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT])
    _bind(u, 'TranslateMessage', w.BOOL, [ctypes.POINTER(w.MSG)])
    _bind(u, 'DispatchMessageW', ctypes.c_ssize_t, [ctypes.POINTER(w.MSG)])
    _bind(u, 'PostMessageW', w.BOOL, [w.HWND, w.UINT, w.WPARAM, w.LPARAM])
    _bind(sh, 'Shell_NotifyIconW', w.BOOL, [w.DWORD, ctypes.POINTER(notify_data)])
