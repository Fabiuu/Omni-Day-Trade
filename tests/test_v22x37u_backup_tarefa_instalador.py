"""v22x37u: checagem estatica da tarefa agendada do backup no instalador."""
from pathlib import Path

R = Path(__file__).resolve().parents[1]


def test_script_tarefa_12_30_baixa_prioridade_start_when_available():
    s = (R / 'ops/painel/omni-backup-task.ps1').read_text(encoding='utf-8')
    assert "'12:30'" in s and '-StartWhenAvailable' in s
    assert '-Priority 7' in s and '-Daily' in s
    assert '--work-root' in s and '--once' in s
    assert 'real.json' not in s


def test_iss_chama_script_e_remove_na_desinstalacao():
    s = (R / 'installer/omni_day_trade.iss').read_text(encoding='utf-8')
    assert 'omni-backup-task.ps1' in s
    assert 'Tasks: backupdiario' in s and '-Remover' in s
