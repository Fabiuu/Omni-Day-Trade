"""Launcher: kernel32 privado com ABI correta (gate Windows 2ef7bd63)."""
from types import SimpleNamespace


def test_lower_priority_usa_kernel32_privado_e_aguenta_handle_grande(monkeypatch):
    """Regressao do ArgumentError do gate Windows: GetCurrentProcess pode
    devolver 2**64-1 (restype HANDLE de outro modulo no windll compartilhado);
    o launcher usa o kernel32 privado e nunca ctypes.windll."""
    from engine.launcher import __main__ as entry
    from engine.launcher import win_api
    chamadas = []

    class K:
        def GetCurrentProcess(self):
            return 2 ** 64 - 1

        def SetPriorityClass(self, h, flag):
            chamadas.append((h, flag))
            return 1

    monkeypatch.setattr(entry, 'os', SimpleNamespace(name='nt'))
    monkeypatch.setattr(win_api, 'kernel32', lambda: K())
    entry._lower_priority()
    assert chamadas == [(2 ** 64 - 1, 0x00004000)]


def test_pid_alive_usa_kernel32_privado(monkeypatch):
    from engine.launcher import controller, win_api
    visto = []

    class K:
        def OpenProcess(self, a, b, pid):
            visto.append(pid)
            return None

    monkeypatch.setattr(controller, 'os', SimpleNamespace(name='nt'))
    monkeypatch.setattr(win_api, 'kernel32', lambda: K())
    assert controller._pid_alive(1234) is False and visto == [1234]
