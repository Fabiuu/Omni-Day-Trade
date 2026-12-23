"""v22x37zz26 (decisão registrada, item 2): teto do fallback em E-12 so no perfil
de producao (env do launcher) com a tolerancia DEMO ativa; default E-8."""
import inspect
import subprocess

import scripts.aceite_1_live_demo as runner
import scripts.launcher_demo_continuo as L
from tests.test_launcher_demo_continuo import _cfg


def test_default_legado_e8():
    assert runner._teto_fallback_s(True, {}) == 8
    assert runner._teto_fallback_s(True, {'ODT_TETO_FALLBACK_E12': '0'}) == 8


def test_producao_e12_com_tolerancia():
    assert runner._teto_fallback_s(True, {'ODT_TETO_FALLBACK_E12': '1'}) == 12


def test_sem_tolerancia_volta_e8_mesmo_com_env():
    assert runner._teto_fallback_s(False, {'ODT_TETO_FALLBACK_E12': '1'}) == 8


def test_timer_e_reancora_usam_o_teto():
    src = inspect.getsource(runner.run)
    # Bug 30: o timer usa o teto da borda (E-2 na borda-40,
    # teto de fallback no legado); a reancora segue no teto
    # de fallback.
    assert '_teto_timer_borda_s(' in src
    assert '_teto_fallback_s())' in src
    assert 'margem_s=_teto_fallback_s()' in src


def test_launcher_do_soak_liga_a_env(tmp_path):
    vistos = {}

    def run_falso(argv, **kw):
        vistos.update(kw.get('env') or {})
        kw['stdout'].write(b'ok\n')
        kw['stdout'].flush()
        return subprocess.CompletedProcess(args=argv, returncode=0)

    L._spawn_default(_cfg(tmp_path), 900005, run=run_falso)
    assert vistos['ODT_TETO_FALLBACK_E12'] == '1'
