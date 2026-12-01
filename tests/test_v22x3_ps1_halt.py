"""v22x3 (decisão registrada): contrato textual dos ps1 do host —
STOP_DONO/STOP sagrados x HALT_SISTEMA automatico, rc 8 limpo."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUP = (ROOT / 'ops/host/supervisor_producao.ps1').read_text(encoding='utf-8')
CTRL = (ROOT / 'ops/host/controlador-ensaio1-live-demo.ps1').read_text(encoding='utf-8')


def test_supervisor_honra_os_tres_sentinelas():
    assert 'Test-ParadaSolicitada' in SUP
    assert "'STOP_DONO'" in SUP
    assert "'HALT_SISTEMA'" in SUP
    # watchdog wrap recebe o halt-file ao lado do stop-file sagrado
    assert "'--halt-file', (Join-Path $Trial.WorkRoot 'HALT_SISTEMA')" in SUP
    assert "'--stop-file', (Join-Path $Trial.WorkRoot 'STOP')" in SUP
    # v22x4 (Driver gate 01:33): watchdog recebe o STOP_DONO tambem
    assert ("'--stop-dono-file', (Join-Path $Trial.WorkRoot 'STOP_DONO')"
            in SUP)


def test_supervisor_rc8_eh_saida_limpa():
    assert '-or $p.ExitCode -eq 8' in SUP


def test_supervisor_alerta_escreve_halt_com_motivo_e_nunca_stop():
    i = SUP.index('function Write-SupervisorAlert')
    trecho = SUP[i:i + 700]
    assert 'HALT_SISTEMA' in trecho
    assert 'motivo' in trecho
    assert "'STOP'" not in trecho.replace('STOP_DONO', '').replace(
        "sentinela sagrada STOP/STOP_DONO", '')


def test_controlador_escreve_halt_sistema_com_motivo():
    assert CTRL.count("'HALT_SISTEMA'") >= 4  # teto, settled, dry, manual_review
    assert 'motivo' in CTRL
    assert 'deadline_stop' in CTRL  # nome da acao preservado
    # a convencao documenta a sentinela sagrada do dono
    assert "'STOP'" in CTRL and "'STOP_DONO'" in CTRL


def test_controlador_nao_escreve_mais_sentinela_sagrada():
    assert "New-Item -ItemType File -Path (Join-Path $Ctx.WorkRoot 'STOP')" not in CTRL
    assert "'STOP') -Force" not in CTRL
