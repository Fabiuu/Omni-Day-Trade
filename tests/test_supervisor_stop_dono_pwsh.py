"""Comportamental no PowerShell: a funcao REAL Test-ParadaSolicitada do
supervisor_producao.ps1 (extraida pelo parser, sem rodar o supervisor)
devolve STOP_DONO quando o arquivo STOP_DONO existe, e STOP_DONO vence STOP
e HALT_SISTEMA. Sem sentinela devolve nulo. Os 4 pontos de chamada do loop
passam o caminho STOP_DONO (o loop faz 'return 0' quando a funcao devolve
algo: fim limpo sem relancar).
Sem pwsh/powershell na maquina: pula localmente; no CI (CI=true) FALHA."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
PS1 = RAIZ / 'ops' / 'host' / 'supervisor_producao.ps1'


def _ps():
    exe = shutil.which('pwsh') or shutil.which('powershell')
    if exe is None:
        if os.environ.get('CI'):
            pytest.fail('pwsh/powershell ausente no CI: o teste STOP_DONO nao rodou')
        pytest.skip('sem PowerShell nesta maquina; roda no CI')
    return exe


_SCRIPT = r'''
$t=$null;$e=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile($env:PS1,[ref]$t,[ref]$e)
if ($e.Count) { throw "parse" }
$fn=$ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Test-ParadaSolicitada' },$true)
Invoke-Expression $fn.Extent.Text
$d=$env:WORK
$s=Join-Path $d 'STOP'; $o=Join-Path $d 'STOP_DONO'; $h=Join-Path $d 'HALT_SISTEMA'
$r=[ordered]@{}
$r.nenhum=[string](Test-ParadaSolicitada $s $o $h)
Set-Content $h 'x'; $r.so_halt=[string](Test-ParadaSolicitada $s $o $h)
Set-Content $s 'x'; $r.stop_e_halt=[string](Test-ParadaSolicitada $s $o $h)
Set-Content $o 'x'; $r.stop_dono_vence=[string](Test-ParadaSolicitada $s $o $h)
Remove-Item $h,$s; $r.so_stop_dono=[string](Test-ParadaSolicitada $s $o $h)
$r | ConvertTo-Json -Compress
'''


def _roda(tmp_path):
    env = dict(os.environ, PS1=str(PS1), WORK=str(tmp_path))
    r = subprocess.run([_ps(), '-NoProfile', '-Command', _SCRIPT], env=env,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_stop_dono_faz_a_funcao_do_supervisor_parar(tmp_path):
    assert _roda(tmp_path) == {
        'nenhum': '', 'so_halt': 'HALT_SISTEMA', 'stop_e_halt': 'STOP',
        'stop_dono_vence': 'STOP_DONO', 'so_stop_dono': 'STOP_DONO'}


def test_todos_os_pontos_de_chamada_passam_o_caminho_stop_dono():
    txt = PS1.read_text(encoding='utf-8-sig')
    chamadas = re.findall(r'Test-ParadaSolicitada \$\w+ \$\w+ \$\w+', txt)
    assert len(chamadas) == 4
    assert set(chamadas) == {'Test-ParadaSolicitada $stopPath $stopDonoPath $haltPath'}


def test_mutante_funcao_sem_checagem_stop_dono_e_detectada(tmp_path, monkeypatch):
    mut = tmp_path / 'sup.ps1'
    src = PS1.read_text(encoding='utf-8-sig').replace(
        "if (Test-Path $StopDonoPath) { return 'STOP_DONO' }", '')
    mut.write_text(src, encoding='utf-8')
    monkeypatch.setattr(__import__(__name__), 'PS1', mut)
    work = tmp_path / 'w'
    work.mkdir()
    assert _roda(work)['stop_dono_vence'] != 'STOP_DONO'
