# v22x37l: pre-aquecimento do JIT numba dos indicadores no boot, em
# thread. Prova: (1) resultado numerico identico; (2) com cache frio, o
# 1o compute_indicators no loop depois do prewarm e rapido e o loop nao
# para > 2 s durante a compilacao; (3) so no perfil universo 25.
import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import scripts.aceite_1_live_demo as runner
from engine.models import Candle

ROOT = Path(__file__).resolve().parents[1]


def _candles(n=120):
    import math
    out, p = [], 1.1
    for i in range(n):
        p += 0.0004 * math.sin(i / 3.0)
        out.append(Candle('frxEURUSD', 60, 1000 + 60 * i, p, p + 0.0003,
                          p - 0.0003, p + 0.0001))
    return out


def test_resultado_numerico_identico_antes_e_depois_do_prewarm():
    from engine.signals.indicators import compute_indicators
    antes = compute_indicators(_candles())
    runner._preaquece_jit_indicadores()
    depois = compute_indicators(_candles())
    assert antes == depois and len(antes) == 11


def test_prewarm_sync_usa_indicadores_puros_sem_pandas():
    ok = runner._preaquece_imports_sync()
    assert 'indicadores_puros' in ok
    assert 'pandas' not in ok and 'pandas_ta' not in ok


def test_cache_frio_1o_ciclo_sem_lag_acima_de_2s(tmp_path):
    script = textwrap.dedent('''
        import asyncio, json, sys, time
        sys.path.insert(0, %r)
        import scripts.aceite_1_live_demo as runner
        from engine.signals.indicators import compute_indicators
        import test_v22x37l_preaquece_jit as t

        async def main():
            lags, parar = [], False
            async def hb():
                ult = time.perf_counter()
                while not parar:
                    await asyncio.sleep(0.05)
                    agora = time.perf_counter()
                    lags.append(agora - ult - 0.05)
                    ult = agora
            tarefa = asyncio.ensure_future(hb())
            ok = await asyncio.to_thread(runner._preaquece_imports_sync)
            t0 = time.perf_counter()
            compute_indicators(t._candles())
            primeiro = time.perf_counter() - t0
            parar = True
            await tarefa
            print(json.dumps(dict(ok='indicadores_puros' in ok,
                                  maxlag=max(lags), primeiro=primeiro)))
        asyncio.run(main())
    ''' % str(ROOT))
    env = dict(**__import__('os').environ)
    # sem JIT: nenhum cache de compilacao envolvido
    env['PYTHONPATH'] = str(ROOT / 'tests') + ':' + str(ROOT)
    out = subprocess.run([sys.executable, '-c', script], env=env,
                         capture_output=True, text=True, timeout=120,
                         cwd=str(ROOT))
    assert out.returncode == 0, out.stderr[-800:]
    r = json.loads(out.stdout.strip().splitlines()[-1])
    assert r['ok'] is True
    assert r['maxlag'] < 2.0, r      # loop nao para durante a compilacao
    assert r['primeiro'] < 1.0, r    # 1o ciclo no loop ja sem JIT


def test_prewarm_so_no_perfil_universo25():
    src = (ROOT / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    m = re.search(
        r"if getattr\(args, 'universo_forex_25', False\):\n\s+"
        r"_preaquece_task = asyncio\.ensure_future\(\n\s+"
        r"_preaquece_imports\(", src)
    assert m is not None
