# f9v (decisão registrada + 11:07:40): suite oficial com pytest -n auto
# (xdist) por padrao, PYTHONHASHSEED=0 fixo no filho, guard bloqueando
# -n de fora (o runner controla o -n), fallback serial sem o xdist e
# RUN_TESTS_SERIAL=1 para depuracao. UMA suite por vez (flock do .sh).
# Ganho medido na avaliacao: 362.4s serial -> 192.4s com -n auto
# (1.88x), 9057p/3s nos dois modos, 0 falhas de estado compartilhado.
import pytest

import scripts.run_tests as rt


def test_guard_bloqueia_n_de_fora_sempre():
    with pytest.raises(SystemExit):
        rt._check_serial(['-q', '-n', 'auto'])
    with pytest.raises(SystemExit):
        rt._check_serial(['--numprocesses=4'])


def test_serial_forcado_so_com_1():
    assert rt._serial_forcado({'RUN_TESTS_SERIAL': '1'}) is True
    assert rt._serial_forcado({'RUN_TESTS_SERIAL': '0'}) is False
    assert rt._serial_forcado({}) is False


def test_usa_xdist_respeita_serial_forcado():
    # com o xdist instalado no venv, o padrao e ligado
    assert rt._xdist_disponivel() is True
    assert rt._usa_xdist({}) is True
    assert rt._usa_xdist({'RUN_TESTS_SERIAL': '1'}) is False


def test_argv_final_n_auto_so_com_xdist():
    assert rt._argv_final(['-q'], xdist_on=True) == ['-n', 'auto', '-q']
    assert rt._argv_final(['-q'], xdist_on=False) == ['-q']
    assert rt._argv_final([], xdist_on=True) == ['-n', 'auto']


def test_env_filho_seed_zero_sempre_e_sem_mutar_o_pai():
    assert rt._env_filho({})['PYTHONHASHSEED'] == '0'
    base = {'OUTRA': 'x', 'PYTHONHASHSEED': '9'}
    out = rt._env_filho(base)
    assert out['PYTHONHASHSEED'] == '0' and out['OUTRA'] == 'x'
    assert base['PYTHONHASHSEED'] == '9'
