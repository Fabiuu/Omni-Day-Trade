"""v22x37x: linha 'Backup ok ha Xh' fixa e pasta do backup criada pela tarefa."""
from pathlib import Path

R = Path(__file__).resolve().parents[1]


def test_linha_fixa_glass_sem_mexer_no_layout():
    s = (R / 'web/app/BackupAviso.tsx').read_text(encoding='utf-8')
    assert "position: 'fixed'" in s and "pointerEvents: 'none'" in s
    assert "'Backup ok ha '" in s and 'backdropFilter' in s
    assert 'animation' not in s and 'transition' not in s
    assert "'Ultimo backup falhou'" in s and 'atrasado' in s


def test_tarefa_cria_pasta_antes_de_registrar():
    s = (R / 'ops/painel/omni-backup-task.ps1').read_text(encoding='utf-8')
    i = s.index('New-Item -ItemType Directory -Force -Path $DriveDir')
    assert 'Test-Path -LiteralPath $DriveDir' in s[:i + 80]
    assert i < s.index('Register-ScheduledTask')
