"""Autovigilância da ponte: amostrada, não é hard cap do sistema."""
from __future__ import annotations
import math
import os
import time
from dataclasses import dataclass
from typing import Callable

class ResourceGuardError(RuntimeError):
    pass

@dataclass(frozen=True)
class Sample:
    rss_bytes: int
    cpu_seconds: float

class WindowsBackend:
    def __init__(self):
        if os.name != 'nt':
            raise ResourceGuardError('Medição Windows indisponível neste sistema.')
        import ctypes as c
        from ctypes import wintypes as w
        self.c=c
        class Counters(c.Structure):
            _fields_=[('cb',w.DWORD),('PageFaultCount',w.DWORD),('PeakWorkingSetSize',c.c_size_t),('WorkingSetSize',c.c_size_t),('QuotaPeakPagedPoolUsage',c.c_size_t),('QuotaPagedPoolUsage',c.c_size_t),('QuotaPeakNonPagedPoolUsage',c.c_size_t),('QuotaNonPagedPoolUsage',c.c_size_t),('PagefileUsage',c.c_size_t),('PeakPagefileUsage',c.c_size_t)]
        self.Counters=Counters
        self.kernel=c.WinDLL('kernel32',use_last_error=True)
        self.psapi=c.WinDLL('psapi',use_last_error=True)
        self.kernel.GetCurrentProcess.argtypes=[];self.kernel.GetCurrentProcess.restype=w.HANDLE
        self.kernel.SetPriorityClass.argtypes=[w.HANDLE,w.DWORD];self.kernel.SetPriorityClass.restype=w.BOOL
        self.psapi.GetProcessMemoryInfo.argtypes=[w.HANDLE,c.POINTER(Counters),w.DWORD];self.psapi.GetProcessMemoryInfo.restype=w.BOOL
        self.handle=self.kernel.GetCurrentProcess()
    def lower_priority(self):
        if not self.kernel.SetPriorityClass(self.handle,0x00004000):
            raise ResourceGuardError('Não foi possível aplicar prioridade baixa.')
    def sample(self):
        counters=self.Counters();counters.cb=self.c.sizeof(counters)
        if not self.psapi.GetProcessMemoryInfo(self.handle,self.c.byref(counters),counters.cb):
            raise ResourceGuardError('Não foi possível medir a memória da ponte.')
        return Sample(int(counters.WorkingSetSize),time.process_time())

try:
    import resource as resource_compat
except ImportError:
    # Windows nao tem 'resource': mesma superficie minima (getrusage com
    # ru_maxrss em KiB, ru_utime/ru_stime em s) via WindowsBackend.
    from types import SimpleNamespace as _NS

    def _getrusage(_who=0):
        cpu = time.process_time()
        try:
            kib = WindowsBackend().sample().rss_bytes // 1024
        except Exception:
            kib = 0
        return _NS(ru_maxrss=kib, ru_utime=cpu, ru_stime=0.0)

    resource_compat = _NS(RUSAGE_SELF=0, getrusage=_getrusage)


class ResourceGuard:
    """Chamador deve executar check_once periodicamente antes de novas ordens.

    Ao disparar, latch permanente: callback uma vez, sem retomada automática.
    Não mata processo por conta própria; entrypoint deve bloquear ordens e fechar.
    """
    def __init__(self,on_trip:Callable[[str],None],*,backend=None,clock=time.monotonic,
                 cpu_count=None,max_memory_bytes=500*1024**2,max_cpu_percent=50.,sustained_s=10.):
        n=cpu_count if cpu_count is not None else os.cpu_count()
        vals=(max_cpu_percent,sustained_s)
        if not n or isinstance(n,bool) or n<1 or max_memory_bytes<=0 or any(not math.isfinite(x) or x<=0 for x in vals) or max_cpu_percent>100:
            raise ValueError('Limites de vigilância inválidos.')
        self.backend=backend;self.clock=clock;self.cpu_count=n
        self.max_memory_bytes=max_memory_bytes;self.max_cpu_percent=max_cpu_percent;self.sustained_s=sustained_s
        self.on_trip=on_trip;self.tripped=False;self.reason=None;self.started=False
        self.previous=None;self.high_since=None;self.last_cpu_percent=None
    def _trip(self,reason):
        if not self.tripped:
            self.tripped=True;self.reason=reason;self.started=False
            self.on_trip(reason)
        return False
    def start(self):
        if self.tripped:return False
        if self.started:return True
        try:
            if self.backend is None:self.backend=WindowsBackend()
            self.backend.lower_priority()
            self.started=True
        except Exception:
            return self._trip('falha_ao_aplicar_vigilancia')
        return self.check_once()
    def stop(self):
        self.started=False;self.previous=None;self.high_since=None
    def check_once(self):
        if self.tripped or not self.started:return False
        try:
            now=self.clock();s=self.backend.sample()
            if (not math.isfinite(now) or isinstance(s.rss_bytes,bool) or not isinstance(s.rss_bytes,int)
                or s.rss_bytes<0 or not math.isfinite(s.cpu_seconds) or s.cpu_seconds<0):
                return self._trip('amostra_invalida')
            if s.rss_bytes>=self.max_memory_bytes:return self._trip('limite_de_memoria')
            if self.previous is not None:
                old_t,old_cpu=self.previous;dt=now-old_t;dcpu=s.cpu_seconds-old_cpu
                if dt<=0 or dcpu<0:return self._trip('relogio_ou_cpu_invalido')
                pct=100*dcpu/dt/self.cpu_count;self.last_cpu_percent=pct
                if pct>=self.max_cpu_percent:
                    if self.high_since is None:self.high_since=old_t
                    if now-self.high_since>=self.sustained_s:return self._trip('cpu_alta_sustentada')
                else:self.high_since=None
            self.previous=(now,s.cpu_seconds)
            return True
        except Exception:
            # Callback failures remain visible: latch was already set, never retry callback.
            if self.tripped:raise
            return self._trip('falha_de_amostragem')
