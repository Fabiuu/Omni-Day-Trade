from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_runner_sem_flag_sintetica():
    src = (ROOT / 'scripts/aceite_1_live_demo.py').read_text()
    assert "--synthetic-r100" not in src
    assert "SYNTHETIC_SYMBOLS = frozenset({'R_100'})" not in src


def test_supervisores_sem_flag_sintetica():
    for rel in ('ops/supervisor_producao.ps1',
                'ops/host/supervisor_producao.ps1',
                'ops/host/supvervisao_ensaio5.ps1'):
        assert '--synthetic-r100' not in (ROOT / rel).read_text(
            encoding='utf-8-sig'), rel


def test_ui_sem_simbolo_sintetico():
    src = (ROOT / 'web/app/config/config-extras.tsx').read_text()
    assert 'symbol=R_100' not in src
    assert 'symbol=frxEURUSD' in src
