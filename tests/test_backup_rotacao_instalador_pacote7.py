import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
ISS = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(encoding='utf-8')
PS1 = (RAIZ / 'ops' / 'painel' / 'omni-backup-task.ps1').read_text(
    encoding='utf-8')
RBD = (RAIZ / 'scripts' / 'run_backup_daily.py').read_text(encoding='utf-8')


def _runs():
    return [ln for ln in ISS.splitlines() if ln.startswith('Filename:')
            and 'omni-backup-task.ps1' in ln and 'Tasks:' in ln]


def test_rotacao_so_com_horario_nas_duas_tarefas():
    linhas = _runs()
    assert len(linhas) == 3
    so_diario = [x for x in linhas if 'Tasks: backupdiario and not backuphorario' in x]
    assert len(so_diario) == 1 and '-Rotacao24h7d' not in so_diario[0]
    ambos = [x for x in linhas if 'Tasks: backupdiario and backuphorario' in x]
    assert len(ambos) == 1 and '-Rotacao24h7d' in ambos[0]
    horario = [x for x in linhas if x.endswith('Tasks: backuphorario')]
    assert len(horario) == 1 and '-Rotacao24h7d' in horario[0]
    nome = [x for x in ISS.splitlines()
            if x.startswith('Name: "backuphorario"')][0]
    assert 'unchecked' not in nome


def test_ps1_repassa_argumento_e_runner_liga_a_flag():
    assert '[switch]$Rotacao24h7d' in PS1
    assert "--rotacao-24h7d" in PS1
    assert "--rotacao-24h7d" in RBD and "os.environ[_rot24.ENV_FLAG] = '1'" in RBD


def test_sem_argumento_a_flag_nao_e_ligada():
    # a flag so e escrita dentro do bloco do argumento
    i = RBD.index("if a.rotacao_24h7d:")
    assert RBD[i:i + 80].count("os.environ[") == 1
