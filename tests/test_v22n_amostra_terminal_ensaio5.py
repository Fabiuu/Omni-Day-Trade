# coding: utf-8
"""v22n f9l (registro:51): amostra terminal no controlador do
ensaio 5 ao detectar a saida do runner - sem ela a ultima linha do
CSV fica ate 1 cadencia aquem de 7200s e o validador (cobertura UTC
monotonica >=7200s) reprova ensaio que cumpriu 120min. Sem afrouxar
o validador nem atribuir cobertura a processo morto.
"""
import pathlib
import shutil
import subprocess
import sys

import pytest

CTRL = pathlib.Path(
    'ops/host/controlador-ensaio5-recursos-v22m.ps1'
).read_text(encoding='utf-8-sig')


def test_amostra_terminal_antes_dos_dois_breaks():
    trecho = CTRL.split('if($p.HasExited){', 1)[1]
    # a amostra terminal vem ANTES do break de fim normal e do de saida
    assert trecho.index('Amostra-Tick $arvoreT') < trecho.index(
        '$fimNormal=$true;break')
    assert trecho.index('Amostra-Tick $arvoreT') < trecho.index(
        '$saiuAntes=$true;break')
    assert "Amostra-Tick $arvorePainelT" in trecho
    assert '[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()' in trecho


def test_borda_relogio_controlado_cobertura_7200():
    # modelo da cadencia com relogio controlado: tick a cada 5s,
    # runner sai exatamente em 7200. SEM amostra terminal a ultima
    # linha e 7195+epsilon < 7200; COM amostra terminal a deteccao
    # (7200+dt) gera linha >= 7200. Processo morto nao ganha linha:
    # so membros vivos (painel) entram na amostra terminal.
    cadencia = 5.0
    duracao_runner = 7200.0
    # ticks vivos do engine: 0,5,...,7195 (proximo seria 7200, mas a
    # checagem HasExited rola antes do tick)
    ticks = []
    t = 0.0
    while t < duracao_runner:
        ticks.append(t)
        t += cadencia
    ultimo_sem_terminal = ticks[-1]
    assert ultimo_sem_terminal < 7200.0  # reproduz o problema
    deteccao = ultimo_sem_terminal + cadencia + 0.3  # jitter do loop
    assert deteccao >= 7200.0
    cobertura_com_terminal = deteccao - ticks[0]
    assert cobertura_com_terminal >= 7200.0


def test_zero_orfaos_apos_smoke_executavel():
    pwsh = shutil.which('pwsh') or shutil.which('powershell')
    if pwsh is None:
        pytest.skip('sem PowerShell nesta maquina; roda no host')
    import tempfile
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='smoke-orfaos-'))
    build = tmp / 'build'
    rec = build / 'ops' / 'host'
    rec.mkdir(parents=True)
    shutil.copy2('ops/host/runner-wrapper-nonadmin.py', rec)
    smoke = pathlib.Path(
        'ops/host/smoke-ensaio5-30s.ps1').resolve()
    marcador = 'filho-orfao-f9l-teste'
    runner = tmp / 'mini_runner.py'
    # filho longo com marcador unico na linha de comando
    runner.write_text(
        "import subprocess,sys,time\n"
        "subprocess.Popen([sys.executable,'-c','import time;"
        "time.sleep(300)#" + marcador + "'])\n"
        "time.sleep(300)\n", encoding='utf-8')
    smoke_dir = tmp / 'smoke'
    proc = subprocess.run(
        [pwsh, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
         str(smoke), '-BuildDir', str(build), '-PythonExe',
         sys.executable, '-RunnerPath', str(runner), '-SmokeDir',
         str(smoke_dir), '-DuracaoS', '3'],
        capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert 'SMOKE_OK' in proc.stdout
    # zero orfaos (Driver: tasklist /FO CSV NAO traz CommandLine -
    # conferir por CIM Win32_Process, como o smoke faz)
    checa = subprocess.run(
        [pwsh, '-NoProfile', '-Command',
         "@(Get-CimInstance Win32_Process | Where-Object { "
         "$_.CommandLine -and $_.CommandLine.Contains('" + marcador +
         "') }).Count"],
        capture_output=True, text=True, timeout=60)
    assert checa.returncode == 0, checa.stderr
    assert checa.stdout.strip() == '0'
