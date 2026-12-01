# coding: utf-8
"""v22n f9l (review do Driver do smoke f9k): contrato fechado do smoke
de 30s. Testes estaticos (execucao real no host, PS5.1).
"""
import pathlib

ARQ = pathlib.Path('ops/host/smoke-ensaio5-30s.ps1')
SMOKE = ARQ.read_text(encoding='utf-8-sig')


def test_smoke_existe_bom_ascii():
    bruto = ARQ.read_bytes()
    assert bruto[:3] == b'\xef\xbb\xbf'
    assert all(b < 128 for b in bruto[3:]), 'smoke precisa ser ASCII'


def test_marcador_por_novidade_nunca_por_pid():
    # Driver bloqueio 1: o venv cria CPython filho e o wrapper grava o
    # pid do filho - procurar o marker por PID do Start-Process erra.
    assert "$proc.Id + '.json'" not in SMOKE
    assert "'runner-privilege-*.json'" in SMOKE
    assert '$marcadoresAntes' in SMOKE
    assert '$marcadoresAntes -notcontains $_.FullName' in SMOKE


def test_painel_real_exe_ou_pid_nunca_python_forcado():
    # Driver bloqueio 1 (f9l): o painel real e ops/painel/
    # iniciar-painel.ps1 (PowerShell -> API + Node + Edge). O smoke
    # aceita o launcher canonico (-PainelExe/-PainelArgs, qualquer
    # executavel) OU a raiz ja lancada (-PainelPid) - nunca interpreta
    # o painel como Python.
    assert "[string]$PainelExe = ''" in SMOKE
    assert '[int]$PainelPid = 0' in SMOKE
    assert "Start-Process -FilePath $PainelExe -ArgumentList $PainelArgs" in SMOKE
    assert 'Get-Process -Id $PainelPid -ErrorAction Stop' in SMOKE
    assert 'iniciar-painel.ps1' in SMOKE
    assert "$PainelPath = ''" not in SMOKE
    # so o RUNNER usa $PythonExe
    assert SMOKE.count('Start-Process -FilePath $PythonExe') == 1


def test_identidade_vinculada_na_largada_e_antes_de_qualquer_stop():
    # Driver bloqueio 2 (f9l): (PID, CreationDate) vinculados na
    # largada e no teardown; Mesmo-Processo confere ANTES DE QUALQUER
    # Stop-Process, nao so do -Force final.
    assert 'function Vincula-Identidade' in SMOKE
    assert 'function Mesmo-Processo' in SMOKE
    assert 'identidade vinculada NA LARGADA' in SMOKE
    i_grac = SMOKE.index('Stop-Process -Id $pidT -ErrorAction SilentlyContinue')
    i_conf = SMOKE.rindex('if (Mesmo-Processo $pidT) {', 0, i_grac)
    assert i_conf != -1 and i_conf < i_grac
    # passada -Force tambem confere
    i_force = SMOKE.index('-Force -ErrorAction SilentlyContinue')
    i_conf2 = SMOKE.rindex('if (Mesmo-Processo ([int]$pidT)) {', 0, i_force)
    assert i_conf2 != -1


def test_teardown_gracioso_wait5s_kill_com_creationdate():
    # decisão registrada + 07:00:59 (mais recente): terminate gracioso em
    # filhos+raiz, espera 5s, kill so no que sobrar com a MESMA
    # CreationDate (pid reciclado nunca morre por engano), ausencia
    # confirmada. (psutil nao se aplica: PS5.1 no host; CIM +
    # Stop-Process e o equivalente.)
    assert 'Get-CimInstance Win32_Process' in SMOKE
    assert 'ParentProcessId' in SMOKE
    assert 'Stop-Process -Id $pidT -ErrorAction SilentlyContinue' in SMOKE
    assert 'Start-Sleep -Seconds 5' in SMOKE
    assert '-Force -ErrorAction SilentlyContinue' in SMOKE
    assert 'function Mesmo-Processo' in SMOKE
    assert 'CreationDate' in SMOKE
    assert "'processos ainda vivos apos teardown: '" in SMOKE


def test_trinta_segundos_completos_e_engine_painel_vivos():
    # Driver bloqueio 3: saida antecipada (mesmo rc 0) NAO e SMOKE_OK;
    # engine+painel vivos o tempo todo; amostra conjunta de CPU.
    assert '[int]$DuracaoS = 30' in SMOKE
    assert '$morreuCedo = $true; break' in SMOKE
    assert "'runner ou painel saiu antes de '" in SMOKE
    assert '$procPainel.HasExited' in SMOKE
    assert 'smoke-cpu-amostra.json' in SMOKE
    assert 'ConvertTo-Json' in SMOKE


def test_resultados_e_lancamento():
    assert "'ops\\host\\runner-wrapper-nonadmin.py'" in SMOKE
    assert '[Parameter(ValueFromRemainingArguments=$true)][string[]]$RunnerArgs' in SMOKE
    assert ".Contains('Traceback')" in SMOKE
    assert 'SMOKE_FAIL' in SMOKE and 'exit 1' in SMOKE
    assert 'SMOKE_OK' in SMOKE and 'exit 0' in SMOKE
