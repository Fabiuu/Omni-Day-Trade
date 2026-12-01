"""Coletores do monitor aceite 5 (DEMO): backend /proc (Linux) e backend ctypes (Windows); stdlib puro, sem rede; mesma interface; sem segredos."""

import os
import sys
import time


def wall_cpu_pct(*, prev_cpu_s, curr_cpu_s, delta_wall_s) -> float:
    for v in (prev_cpu_s, curr_cpu_s, delta_wall_s):
        if (type(v) is not int and type(v) is not float):
            raise ValueError('invalid_wall_cpu_delta')
    if delta_wall_s <= 0 or (curr_cpu_s - prev_cpu_s) < 0:
        raise ValueError('invalid_wall_cpu_delta')
    return 100.0 * (curr_cpu_s - prev_cpu_s) / delta_wall_s


class ProcCollector:
    __slots__ = ('_prev',)

    def __init__(self):
        self._prev = None

    def machine_mem_pct(self) -> float:
        with open('/proc/meminfo', 'r') as f:
            lines = f.readlines()
        mem_total = None
        mem_available = None
        for line in lines:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == 'MemTotal:':
                mem_total = int(parts[1])
            elif parts[0] == 'MemAvailable:':
                mem_available = int(parts[1])
        if mem_total is None or mem_available is None or mem_total <= 0:
            raise ValueError('invalid_meminfo')
        return 100.0 * (mem_total - mem_available) / mem_total

    def process_sample(self, pid) -> dict:
        if type(pid) is not int or pid <= 0:
            raise ValueError('invalid_pid')
        with open('/proc/%d/stat' % pid, 'r') as f:
            text = f.read().strip()
        idx = text.rfind(')')
        if idx == -1:
            raise ValueError('invalid_pid_stat')
        after = text[idx + 1:].split()
        if len(after) < 22:
            raise ValueError('invalid_pid_stat')
        try:
            utime = int(after[11])
            stime = int(after[12])
            rss_pages = int(after[21])
        except ValueError:
            raise ValueError('invalid_pid_stat')
        with open('/proc/stat', 'r') as f:
            cpu_line = f.readline()
        if not cpu_line.startswith('cpu '):
            raise ValueError('invalid_cpu_delta')
        try:
            total = sum(int(x) for x in cpu_line.split()[1:])
        except ValueError:
            raise ValueError('invalid_cpu_delta')
        page_size = os.sysconf('SC_PAGE_SIZE')
        rss_mb = round(rss_pages * page_size / 1048576.0, 1)
        cpu_pct = None
        if self._prev is not None:
            prev_utime, prev_stime, prev_total = self._prev
            delta_total = total - prev_total
            delta_proc = (utime + stime) - (prev_utime + prev_stime)
            if delta_total < 0 or delta_proc < 0:
                raise ValueError('invalid_cpu_delta')
            if delta_total > 0:
                cpu_count = os.cpu_count() or 1
                cpu_pct = round(100.0 * cpu_count * delta_proc
                                / delta_total, 1)
        self._prev = (utime, stime, total)
        return {'state': 'ok', 'rss_mb': rss_mb, 'cpu_pct': cpu_pct}


class WindowsCtypesCollector:
    __slots__ = ('_prev', '_kernel32')

    def __init__(self):
        if sys.platform != 'win32':
            raise ValueError('windows_collector_unavailable')
        import ctypes
        self._kernel32 = ctypes.windll.kernel32
        self._prev = None

    def machine_mem_pct(self) -> float:
        import ctypes
        from ctypes import wintypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ('dwLength', wintypes.DWORD),
                ('dwMemoryLoad', wintypes.DWORD),
                ('ullTotalPhys', ctypes.c_uint64),
                ('ullAvailPhys', ctypes.c_uint64),
                ('ullTotalPageFile', ctypes.c_uint64),
                ('ullAvailPageFile', ctypes.c_uint64),
                ('ullTotalVirtual', ctypes.c_uint64),
                ('ullAvailVirtual', ctypes.c_uint64),
                ('ullAvailExtendedVirtual', ctypes.c_uint64),
            ]

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(status)
        ok = self._kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        if ok == 0:
            raise ValueError('meminfo_query_failed')
        if status.ullTotalPhys <= 0:
            raise ValueError('invalid_meminfo')
        return 100.0 * (status.ullTotalPhys - status.ullAvailPhys) \
            / status.ullTotalPhys

    def process_sample(self, pid) -> dict:
        import ctypes
        from ctypes import wintypes

        if type(pid) is not int or pid <= 0:
            raise ValueError('invalid_pid')

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ('cb', wintypes.DWORD),
                ('PageFaultCount', wintypes.DWORD),
                ('PeakWorkingSetSize', ctypes.c_size_t),
                ('WorkingSetSize', ctypes.c_size_t),
                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                ('PagefileUsage', ctypes.c_size_t),
                ('PeakPagefileUsage', ctypes.c_size_t),
            ]

        class FILETIME(ctypes.Structure):
            _fields_ = [
                ('dwLowDateTime', wintypes.DWORD),
                ('dwHighDateTime', wintypes.DWORD),
            ]

        handle = self._kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            raise FileNotFoundError(pid)
        try:
            pmc = PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(pmc)
            ok = self._kernel32.K32GetProcessMemoryInfo(
                handle, ctypes.byref(pmc), ctypes.sizeof(pmc))
            if ok == 0:
                raise ValueError('process_memory_query_failed')
            rss_mb = round(pmc.WorkingSetSize / 1048576.0, 1)
            creation = FILETIME()
            exit_ = FILETIME()
            ker = FILETIME()
            usr = FILETIME()
            ok = self._kernel32.GetProcessTimes(
                handle, ctypes.byref(creation), ctypes.byref(exit_),
                ctypes.byref(ker), ctypes.byref(usr))
            if ok == 0:
                raise ValueError('process_times_query_failed')
            cpu_s = (((ker.dwHighDateTime << 32) | ker.dwLowDateTime)
                     + ((usr.dwHighDateTime << 32) | usr.dwLowDateTime)) \
                / 10000000.0
            now = time.time()
            cpu_pct = None
            if self._prev is not None:
                prev_cpu_s, prev_now = self._prev
                cpu_pct = round(wall_cpu_pct(prev_cpu_s=prev_cpu_s,
                                             curr_cpu_s=cpu_s,
                                             delta_wall_s=now - prev_now), 1)
            self._prev = (cpu_s, now)
        finally:
            self._kernel32.CloseHandle(handle)
        return {'state': 'ok', 'rss_mb': rss_mb, 'cpu_pct': cpu_pct}


def select_collector(name='auto'):
    if type(name) is not str or name not in ('auto', 'proc', 'windows'):
        raise ValueError('invalid_collector_name')
    if name == 'proc':
        return ProcCollector()
    if name == 'windows':
        return WindowsCtypesCollector()
    return WindowsCtypesCollector() if sys.platform == 'win32' \
        else ProcCollector()
