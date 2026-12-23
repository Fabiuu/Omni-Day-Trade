# Item 31: indicadores/chart/base sem pandas/pandas_ta/numba no motor.
import json
import math
import subprocess
import sys
from pathlib import Path

from engine.models import Candle
from engine.signals.chart_study import compute_chart_study
from engine.signals.indicators import compute_indicators

ROOT = Path(__file__).resolve().parents[1]


def _candles(n=120):
    out, preco = [], 1.1
    for i in range(n):
        preco += 0.0004 * math.sin(i / 3.0)
        out.append(Candle('frxEURUSD', 60, 1000 + 60 * i, preco,
                          preco + 0.0003, preco - 0.0003,
                          preco + 0.0001))
    return out


def test_valores_dourados_equivalentes_ao_caminho_anterior():
    esperado = {
        'rsi_14': 61.32889168713431,
        'macd': -4.428965600156154e-05,
        'macd_signal': -0.0001319369130669264,
        'macd_hist': 8.764725706536487e-05,
        'bb_upper': 1.1030481842810609,
        'bb_mid': 1.1013243707245262,
        'bb_lower': 1.0996005571679914,
        'atr_14': 0.0006359685060883501,
        'ema_20': 1.1011062913021648,
        'ema_50': 1.1011893359698588,
        'adx_14': 20.408275413061258,
    }
    obtido = compute_indicators(_candles())
    assert obtido.keys() == esperado.keys()
    for nome, valor in esperado.items():
        assert math.isclose(obtido[nome], valor, rel_tol=1e-12,
                            abs_tol=1e-15), nome
    assert compute_chart_study(_candles())['plus_di_cross'] == 1


def test_motor_nao_importa_modulos_pesados():
    script = """
import json, math, sys
sys.path.insert(0, %r)
from engine.models import Candle
from engine.signals.indicators import compute_indicators
from engine.signals.chart_study import compute_chart_study
from engine.data.base_study import compute_base_study
import scripts.aceite_1_live_demo as runner
cs=[]; p=1.1
for i in range(500):
    p += 0.0004 * math.sin(i / 3.0)
    cs.append(Candle('frxEURUSD', 60, 1000 + 60*i, p,
                     p+0.0003, p-0.0003, p+0.0001))
compute_indicators(cs)
compute_chart_study(cs)
compute_base_study(cs)
ok = runner._preaquece_imports_sync()
print(json.dumps({'ok': ok,
                  'pesados': [m for m in ('pandas', 'pandas_ta', 'numba')
                              if m in sys.modules]}))
""" % str(ROOT)
    out = subprocess.run([sys.executable, '-c', script], cwd=str(ROOT),
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-1000:]
    resultado = json.loads(out.stdout.strip().splitlines()[-1])
    assert resultado['pesados'] == []
    assert 'indicadores_puros' in resultado['ok']
