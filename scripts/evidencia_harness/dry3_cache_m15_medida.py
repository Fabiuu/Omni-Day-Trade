"""Dry 3 (estudo base M15 + NUMERICO): mede SEPARADO a construcao do cache
M15 (coleta read-only + compute_base_study) antes do dry numerico.

Constroi work_root/base-study/<par>.json pelos MESMOS caminhos do runner
(_m15_coleta, _compute_estudo_em_processo, _grava_base_study_doc) e
registra por par: coleta_s, compute_s, velas e o pico de RAM do SISTEMA
(%) amostrado a cada 0,5 s (a mesma metrica dos dries). Nao opera, nao
toca motor/perfil/memoria; escreve so em --work-root/base-study e em
--out (JSON).

  python scripts/evidencia_harness/dry3_cache_m15_medida.py \
      --work-root <pasta work> --out medida-cache-m15.json [--pares a,b]
"""
import argparse
import asyncio
import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

PARES_25 = (
    'frxAUDCAD', 'frxAUDCHF', 'frxAUDJPY', 'frxAUDNZD', 'frxAUDUSD',
    'frxEURAUD', 'frxEURCAD', 'frxEURCHF', 'frxEURGBP', 'frxEURJPY',
    'frxEURNZD', 'frxEURUSD', 'frxGBPAUD', 'frxGBPCAD', 'frxGBPCHF',
    'frxGBPJPY', 'frxGBPNZD', 'frxGBPUSD', 'frxNZDJPY', 'frxNZDUSD',
    'frxUSDCAD', 'frxUSDCHF', 'frxUSDJPY', 'frxUSDMXN', 'frxUSDPLN')


def ram_sistema_pct():
    """% de RAM do sistema em uso (Windows: GlobalMemoryStatusEx; Linux:
    /proc/meminfo). None se indisponivel."""
    try:
        if os.name == 'nt':
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [('l', ctypes.c_ulong), ('load', ctypes.c_ulong),
                            ('a', ctypes.c_ulonglong),
                            ('b', ctypes.c_ulonglong),
                            ('c', ctypes.c_ulonglong),
                            ('d', ctypes.c_ulonglong),
                            ('e', ctypes.c_ulonglong),
                            ('f', ctypes.c_ulonglong),
                            ('g', ctypes.c_ulonglong)]
            m = MS()
            m.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return float(m.load)
        d = {}
        for ln in Path('/proc/meminfo').read_text().splitlines():
            k, _, v = ln.partition(':')
            d[k] = int(v.split()[0])
        return round(100.0 * (1 - d['MemAvailable'] / d['MemTotal']), 2)
    except Exception:
        return None


class Amostrador:
    def __init__(self, intervalo=0.5, leitor=ram_sistema_pct):
        self.pico = None
        self.base = leitor()
        self._p = False
        self._i = intervalo
        self._l = leitor
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._p:
            v = self._l()
            if v is not None and (self.pico is None or v > self.pico):
                self.pico = v
            time.sleep(self._i)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *a):
        self._p = True
        self._t.join(2)
        v = self._l()
        if v is not None and (self.pico is None or v > self.pico):
            self.pico = v


async def mede(work_root, pares, coleta, compute, grava, hoje,
               relogio=time.monotonic):
    """Por par: coleta_s, compute_s, velas, celulas. coleta/compute/grava
    injetaveis (teste); falha de um par nao derruba os demais."""
    linhas = []
    for s in pares:
        L = {'par': s, 'ok': False}
        t0 = relogio()
        try:
            velas = await coleta(s)
        except Exception as exc:
            velas = None
            L['erro'] = type(exc).__name__
        L['coleta_s'] = round(relogio() - t0, 3)
        if velas:
            L['velas'] = len(velas)
            t1 = relogio()
            estudo = await compute(velas)
            L['compute_s'] = round(relogio() - t1, 3)
            if estudo is not None:
                await asyncio.to_thread(grava, work_root, s, hoje, estudo)
                L['celulas'] = len(estudo)
                L['ok'] = True
        linhas.append(L)
    return linhas


def resumo(linhas, ram_base, ram_pico, total_s):
    return {'pares': linhas,
            'pares_ok': sum(1 for x in linhas if x['ok']),
            'coleta_total_s': round(sum(x.get('coleta_s', 0)
                                        for x in linhas), 3),
            'compute_total_s': round(sum(x.get('compute_s', 0)
                                         for x in linhas), 3),
            'total_s': round(total_s, 3),
            'ram_sistema_base_pct': ram_base,
            'ram_sistema_pico_pct': ram_pico}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--work-root', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--pares', default='')
    a = ap.parse_args(argv)
    import scripts.aceite_1_live_demo as acc
    pares = [s for s in a.pares.split(',') if s] or list(PARES_25)
    hoje = time.strftime('%Y-%m-%d', time.gmtime())

    async def _coleta(s):
        return await asyncio.wait_for(acc._m15_coleta(None, s), 60)

    async def _compute(v):
        return await acc._compute_estudo_em_processo(v, timeout_s=180.0)

    t0 = time.monotonic()
    with Amostrador() as am:
        linhas = asyncio.run(mede(a.work_root, pares, _coleta, _compute,
                                  acc._grava_base_study_doc, hoje))
    r = resumo(linhas, am.base, am.pico, time.monotonic() - t0)
    Path(a.out).write_text(json.dumps(r, indent=1, sort_keys=True),
                           encoding='utf-8')
    print('pares_ok=%d/%d coleta=%.1fs compute=%.1fs ram_base=%s ram_pico=%s'
          % (r['pares_ok'], len(pares), r['coleta_total_s'],
             r['compute_total_s'], r['ram_sistema_base_pct'],
             r['ram_sistema_pico_pct']))
    return 0 if r['pares_ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
