"""Wrappers .cmd (pacote 4): o Agendador do Windows nao tem env por task, entao a tarefa
chama um .cmd versionado que liga a flag so no processo filho. Linux: contrato estatico.
Windows (gate do ): EXECUTA cada wrapper com alvo fake e confere rc propagado, argumento
com espacos e a flag no processo filho."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / 'scripts' / 'boot'
WRAPPERS = {'motor_anti_overfit.cmd': 'ODT_ANTI_OVERFIT',
            'noticias_trading_times.cmd': 'ODT_TRADING_TIMES_CHECK'}


@pytest.mark.parametrize('nome,flag', sorted(WRAPPERS.items()))
def test_contrato_estatico_do_wrapper(nome, flag):
    raw = (BOOT / nome).read_bytes()
    raw.decode('ascii')                                   # sem acento/BOM
    assert b'\r\n' in raw and b'\n' not in raw.replace(b'\r\n', b'')   # CRLF
    t = raw.decode('ascii')
    assert 'set "%s=1"' % flag in t and 'setlocal' in t
    assert 'exit /b %ERRORLEVEL%' in t                    # propaga o rc do filho
    assert 'shift' in t and '%~1' in t and '%ARGS%' in t   # repassa argumentos
    assert t.count('=1"') == 1                            # so a flag do proprio wrapper
    for outra in set(WRAPPERS.values()) - {flag}:
        assert outra not in t


def test_instaladores_apontam_para_os_wrappers():
    v2 = (ROOT / 'scripts/boot/instala_tarefa_boot_v2.ps1').read_text(encoding='utf-8-sig')
    assert "motor_anti_overfit.cmd" in v2 and "-Execute 'cmd.exe'" in v2
    assert "-Execute $Python " not in v2
    nw = (ROOT / 'scripts/install_news_runtime_task.ps1').read_text(encoding='utf-8')
    assert 'noticias_trading_times.cmd' in nw and "-Execute 'cmd.exe'" in nw
    assert '-Execute $PythonExe' not in nw
    assert "$PythonExe = $windowless" in nw               # continua pythonw (sem janela)


def _alvo_fake(tmp_path):
    d = tmp_path / 'pasta com espaco'
    d.mkdir()
    s = d / 'alvo.py'
    s.write_text(
        'import os, sys\n'
        'open(sys.argv[1], "w").write("flag=%r args=%r" % ('
        'os.environ.get("ODT_ANTI_OVERFIT", "") + "|" + os.environ.get("ODT_TRADING_TIMES_CHECK", ""), '
        'sys.argv[2:]))\n'
        'sys.exit(int(sys.argv[2]))\n', encoding='utf-8')
    return s


@pytest.mark.skipif(os.name != 'nt', reason='executa cmd.exe: so no gate Windows')
@pytest.mark.parametrize('nome,esperada', [('motor_anti_overfit.cmd', 'flag=\'1|\''),
                                           ('noticias_trading_times.cmd', 'flag=\'|1\'')])
@pytest.mark.parametrize('rc', [0, 7])
def test_executa_wrapper_rc_args_e_flag_no_filho(tmp_path, nome, esperada, rc):
    alvo = _alvo_fake(tmp_path)
    saida = tmp_path / 'pasta com espaco' / 'saida.txt'
    # string unica (sem re-escape do list2cmdline): mesma forma da acao da tarefa
    cmd = 'cmd.exe /c ""%s" "%s" "%s" "%s" %d "um dois""' % (
        BOOT / nome, sys.executable, alvo, saida, rc)
    env = {k: v for k, v in os.environ.items()
           if k not in ('ODT_ANTI_OVERFIT', 'ODT_TRADING_TIMES_CHECK')}
    p = subprocess.run(cmd, env=env, capture_output=True, timeout=60)
    assert p.returncode == rc, (p.returncode, p.stderr[-300:])
    txt = saida.read_text()
    assert esperada in txt and "'um dois'" in txt
    assert 'ODT_ANTI_OVERFIT' not in os.environ         # nao vazou para o pai
