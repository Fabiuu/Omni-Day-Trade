"""Bandeja do Windows via ctypes (stdlib; sem dependência nova). NÃO TESTADO em Windows.

Janela oculta de mensagens + Shell_NotifyIcon. Clique esquerdo: Abrir.
Clique direito: menu Abrir / Sair. Sem registro de inicialização, sem rede.
Só importa no Windows.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from engine.launcher import win_api

WM_USER = 0x0400
WM_TRAY = WM_USER + 20
WM_CLOSE, WM_DESTROY, WM_COMMAND = 0x0010, 0x0002, 0x0111
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
ID_OPEN, ID_QUIT = 1001, 1002
TPM_RETURNCMD = 0x0100
IDI_APPLICATION = 32512

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HANDLE),
                ("szTip", wintypes.WCHAR * 128)]


class Tray:
    def __init__(self, tip, on_open, on_quit):
        self.tip, self.on_open, self.on_quit = tip, on_open, on_quit
        self.hwnd = None
        self._nid = None
        self._pending_tip = None  # status recebido ANTES do ícone existir
        self.ui_status_failed = False  # True se um NIM_MODIFY foi recusado
        self._proc = WNDPROC(self._wndproc)  # manter referência

    def _wndproc(self, hwnd, msg, wp, lp):
        u32 = win_api.tray_dlls(WNDCLASS, NOTIFYICONDATA)[0]
        if msg == WM_TRAY:
            if lp == WM_LBUTTONUP:
                self.on_open()
            elif lp == WM_RBUTTONUP:
                m = u32.CreatePopupMenu()
                u32.AppendMenuW(m, 0, ID_OPEN, "Abrir Omni Day Trade")
                u32.AppendMenuW(m, 0, ID_QUIT, "Sair")
                pt = wintypes.POINT()
                u32.GetCursorPos(ctypes.byref(pt))
                u32.SetForegroundWindow(hwnd)
                cmd = u32.TrackPopupMenu(m, TPM_RETURNCMD, pt.x, pt.y, 0, hwnd, None)
                u32.DestroyMenu(m)
                if cmd == ID_OPEN:
                    self.on_open()
                elif cmd == ID_QUIT:
                    self.on_quit()
            return 0
        if msg == WM_DESTROY:
            u32.PostQuitMessage(0)
            return 0
        return u32.DefWindowProcW(hwnd, msg, wp, lp)

    def run(self, on_ready):
        """Bloqueia no loop de mensagens (thread principal). Volta após stop().

        on_ready(True) só depois que Shell_NotifyIconW(NIM_ADD) deu certo.
        Se falhar: on_ready(False), limpa a janela oculta e devolve False.
        Devolve True na saída normal."""
        u32, k32, sh = win_api.tray_dlls(WNDCLASS, NOTIFYICONDATA)
        hinst = k32.GetModuleHandleW(None)
        wc = WNDCLASS()
        wc.lpfnWndProc, wc.hInstance = self._proc, hinst
        wc.lpszClassName = "OmniDayTradeTray"
        u32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = u32.CreateWindowExW(0, wc.lpszClassName, "Omni Day Trade", 0,
                                        0, 0, 0, 0, None, None, hinst, None)
        nid = NOTIFYICONDATA()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATA)
        nid.hWnd, nid.uID = self.hwnd, 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = u32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))
        nid.szTip = self.tip[:127]
        self._nid = nid
        if not sh.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
            u32.DestroyWindow(self.hwnd)
            self.hwnd = None
            on_ready(False)
            return False
        on_ready(True)
        if self._pending_tip is not None:
            # Status que chegou ANTES do ícone existir: aplicado AGORA,
            # depois do NIM_ADD. Resultado CONFERIDO: recusa marca
            # ui_status_failed (nunca alegamos sinalização garantida).
            self._nid.szTip = self._pending_tip
            if not sh.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._nid)):
                self.ui_status_failed = True
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
        sh.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
        return True

    def set_status(self, status, detail=""):
        """Atualiza o texto do ícone. Só aplica DEPOIS do NIM_ADD (antes
        disso self._nid nem existe): um status anterior fica PENDENTE e o
        run() o aplica ao criar o ícone. Retorno TRÍSTATO: True = NIM_MODIFY
        aceito; None = PENDENTE (sem ícone ainda; run() aplicará); False =
        RECUSADO (falha de UI real; ui_status_failed=True). NUNCA alegue
        sinalização garantida. Chamável de outra thread (ex.: morte
        espontânea do worker)."""
        tip = f"{self.tip} - {status}" + (f": {detail}" if detail else "")
        self._pending_tip = tip[:127]
        if not self.hwnd or self._nid is None:
            return None  # pendente para o run()
        self._nid.szTip = self._pending_tip
        ok = bool(win_api.tray_dlls(WNDCLASS, NOTIFYICONDATA)[2].Shell_NotifyIconW(
            NIM_MODIFY, ctypes.byref(self._nid)))
        if not ok:
            self.ui_status_failed = True
        return ok

    def stop(self):
        """Pode ser chamado de qualquer thread."""
        if self.hwnd:
            u32 = win_api.tray_dlls(WNDCLASS, NOTIFYICONDATA)[0]
            u32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            u32.PostMessageW(self.hwnd, WM_DESTROY, 0, 0)
