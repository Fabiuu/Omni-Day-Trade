"""resource_compat: modulos que usavam 'resource' importam sem ele (Windows)."""
import subprocess
import sys

import pytest

CODIGO = (
    "import sys; sys.modules['resource'] = None; sys.path.insert(0, '.')\n"
    "import engine.jobs.forex_public_smoke, engine.jobs.hunter_shadow_rehearsal as h\nassert h.resource.getrusage(h.resource.RUSAGE_SELF).ru_utime >= 0\n"
    "from engine.relay.resource_guard import resource_compat as r\n"
    "ru = r.getrusage(r.RUSAGE_SELF)\n"
    "assert ru.ru_maxrss >= 0 and ru.ru_utime >= 0 and ru.ru_stime == 0.0\n"
    "print('ok')\n")


def test_import_e_getrusage_sem_modulo_resource():
    out = subprocess.run([sys.executable, '-c', CODIGO], capture_output=True,
                         text=True, timeout=60)
    assert out.returncode == 0 and out.stdout.strip() == 'ok', out.stderr[-400:]


@pytest.mark.skipif(sys.platform == 'win32', reason='o modulo resource nao existe no Windows (o outro teste cobre o fallback)')
def test_com_resource_real_e_o_proprio_modulo():
    import resource
    from engine.relay.resource_guard import resource_compat
    assert resource_compat is resource
