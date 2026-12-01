"""Pacote 6: gate manual de nova tentativa no supervisor (estatico, OFF por
padrao) e arquivo VERSION para o commit do diag. O comportamento PowerShell
so o Driver prova."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE_IF = ("if ($cleanExit -and ($Cfg.ExigirGateNovaTentativa -or "
           "$env:ODT_EXIGIR_GATE_NOVA_TENTATIVA -eq '1')) {")
SUP = ROOT / 'ops' / 'host' / 'supervisor_producao.ps1'


def _src():
    return SUP.read_text(encoding='utf-8-sig')


def test_switch_existe_e_e_off_por_padrao():
    s = _src()
    assert re.search(r'\[switch\]\$ExigirGateNovaTentativa,', s)
    assert 'ExigirGateNovaTentativa = [bool]$ExigirGateNovaTentativa;' in s


def test_gate_so_age_sob_saida_limpa_e_switch_antes_dos_limites():
    s = _src()
    i = s.index(GATE_IF)
    assert i < s.index('if ($Cfg.MaxRelaunchesGlobal -gt 0 -and')
    assert i > s.index("$parada = Test-ParadaSolicitada $stopPath")
    bloco = s[i:s.index('if ($Cfg.MaxRelaunchesGlobal -gt 0 -and')]
    assert 'return 0' in bloco and '$gate.Por' in bloco
    assert 'GATE_NOVA_TENTATIVA.usado-' in bloco


def test_gate_nao_toca_sentinelas_sagradas():
    s = _src()
    i = s.index('function Read-GateNovaTentativa')
    j = s.index('function Write-SupervisorAlert')
    assert 'STOP' not in s[i:j] and 'HALT_SISTEMA' not in s[i:j]
    k = s.index(GATE_IF)
    bloco = s[k:s.index('if ($Cfg.MaxRelaunchesGlobal -gt 0 -and')]
    assert 'STOP' not in bloco and 'Remove-Item' not in bloco


def test_gate_valida_campos_e_idade():
    s = _src()
    i = s.index('function Read-GateNovaTentativa')
    f = s[i:s.index('function Write-SupervisorAlert')]
    for tok in ('liberado_por', 'ts_epoch', 'MaxIdadeSeg = 900',
                'Length -gt 64', 'Protect-Diag'):
        assert tok in f


def test_grava_version_e_diag_le_version(tmp_path):
    h = 'c' * 40
    r = subprocess.run([sys.executable, '-B',
                        str(ROOT / 'scripts' / 'grava_version.py'),
                        '--commit', h, '--dest', str(tmp_path)],
                       capture_output=True, text=True)
    assert r.returncode == 0 and (tmp_path / 'VERSION').read_text() == h + '\n'
    from engine.ops import news_boot_diag as d
    assert d.diagnostico({}, raiz=tmp_path)['commit'] == h
    ruim = subprocess.run([sys.executable, '-B',
                           str(ROOT / 'scripts' / 'grava_version.py'),
                           '--commit', 'zz', '--dest', str(tmp_path)],
                          capture_output=True, text=True)
    assert ruim.returncode == 2


def test_log_de_recusa_distingue_expirado_com_idade_e_preserva_arquivo():
    s = _src()
    assert "Razao = 'expirado'; Idade = $idade" in s
    for razao in ('json_invalido', 'sem_liberado_por', 'ts_invalido',
                  'futuro', 'expirado'):
        assert "Razao = '%s'" % razao in s
    assert 'idade={0}s limite=900s' in s
    assert 'arquivo preservado, nao consumido' in s


def test_harness_windows_a_a_d_existe_e_usa_workroot_isolado():
    h = (ROOT / 'ops' / 'host' /
         'harness-gate-nova-tentativa.ps1').read_text(encoding='utf-8')
    for caso in ("Reset-Case 'A'", "Reset-Case 'B'", "Reset-Case 'C'",
                 "Reset-Case 'D1'", "Reset-Case 'D2'"):
        assert caso in h
    assert '.test-gate/' in h and 'MaxMinutes = 2' in h
    assert 'STOP_DONO' not in h and 'HALT_SISTEMA' not in h
