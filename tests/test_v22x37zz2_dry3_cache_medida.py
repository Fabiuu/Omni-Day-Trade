"""v22x37zz2: medida separada do cache M15 do dry 3 (sem rede)."""
import asyncio
import importlib.util
import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    'dry3m', RAIZ / 'scripts/evidencia_harness/dry3_cache_m15_medida.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_mede_separa_coleta_e_compute_e_tolera_falha(tmp_path):
    t = [0.0]

    def rel():
        t[0] += 1.0
        return t[0]

    async def coleta(s):
        if s == 'frxBAD':
            raise OSError('x')
        return [1] * 300

    async def compute(v):
        return {(1, 'a'): {}} if len(v) == 300 else None
    gravados = []
    linhas = asyncio.run(m.mede(
        tmp_path, ['frxEURUSD', 'frxBAD'], coleta, compute,
        lambda w, s, h, e: gravados.append((s, h)), '2026-11-26', rel))
    assert linhas[0]['ok'] and linhas[0]['velas'] == 300
    assert linhas[0]['coleta_s'] == 1.0 and linhas[0]['compute_s'] == 1.0
    assert linhas[1]['ok'] is False and linhas[1]['erro'] == 'OSError'
    assert gravados == [('frxEURUSD', '2026-11-26')]
    r = m.resumo(linhas, 50.0, 70.5, 9.0)
    assert r['pares_ok'] == 1 and r['coleta_total_s'] == 2.0
    assert r['compute_total_s'] == 1.0 and r['ram_sistema_pico_pct'] == 70.5


def test_amostrador_pega_o_pico():
    vals = iter([40.0, 55.0, 80.0, 60.0] + [60.0] * 50)
    with m.Amostrador(intervalo=0.01, leitor=lambda: next(vals)) as am:
        import time
        time.sleep(0.1)
    assert am.base == 40.0 and am.pico >= 80.0


def test_ram_sistema_devolve_numero_ou_none():
    v = m.ram_sistema_pct()
    assert v is None or 0 <= v <= 100


def test_grava_cache_no_formato_do_runner(tmp_path):
    import scripts.aceite_1_live_demo as acc
    acc._grava_base_study_doc(tmp_path, 'frxEURUSD', '2026-11-26',
                              {(10, 'rsi_extreme'): {'rate': .6, 'n': 40,
                                                     'n_valid': 12}})
    d = json.loads((tmp_path / 'base-study' / 'frxEURUSD.json').read_text())
    assert d['date'] == '2026-11-26' and '10|rsi_extreme' in d['study']
