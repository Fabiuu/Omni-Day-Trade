"""Pacote 7: backup HORARIO agendado pelo instalador (checkbox desmarcada),
tarefa separada da diaria, teto 3 GB + 5 GB livres que so SUSPENDEM novos
backups (nunca apagam). Local: leitura estatica do .iss/.ps1 e do runner;
quem prova o agendador e o Windows."""
import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ISS = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(encoding='utf-8')
PS1 = (RAIZ / 'ops' / 'painel' / 'omni-backup-task.ps1').read_text(
    encoding='utf-8')


def _rbd():
    spec = importlib.util.spec_from_file_location(
        'rbd_p7', RAIZ / 'scripts' / 'run_backup_daily.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_iss_horario_marcado_por_padrao_e_diario_intacto():
    linha = [ln for ln in ISS.splitlines()
             if ln.startswith('Name: "backuphorario"')][0]
    assert 'unchecked' not in linha
    diario = [ln for ln in ISS.splitlines()
              if ln.startswith('Name: "backupdiario"')][0]
    assert 'unchecked' not in diario
    run = [ln for ln in ISS.splitlines()
           if 'Tasks: backuphorario' in ln][0]
    assert '-Horario' in run and '-TetoMb 3072' in run
    assert '-MargemMb 5120' in run
    run_d = [ln for ln in ISS.splitlines() if 'Tasks: backupdiario' in ln][0]
    assert '-Horario' not in run_d


def test_ps1_tarefa_horaria_separada_da_diaria():
    assert "if($Horario){$base='BackupHorario'}" in PS1
    assert "$base='BackupDiario'" in PS1
    assert '--teto-mb' in PS1 and '--margem-mb' in PS1
    assert 'Remove' not in PS1.replace('Remover', '')   # nunca apaga backup


def test_runner_teto_e_margem_so_com_argumentos(tmp_path, monkeypatch):
    m = _rbd()
    import engine.ops.backup_espaco as esp
    vistos = []
    real = esp.avalia

    def espia(pastas, *, env=None, livre_bytes=None):
        vistos.append(env)
        return real(pastas, env=env, livre_bytes=livre_bytes)
    monkeypatch.setattr(m.backup_espaco, 'avalia', espia)
    monkeypatch.setattr(m, 'run_backup', lambda *a, **k: None)
    monkeypatch.delenv(esp.ENV_TETO, raising=False)
    monkeypatch.delenv(esp.ENV_MARGEM, raising=False)
    (tmp_path / 'r').mkdir()
    (tmp_path / 'd').mkdir()
    m.main(str(tmp_path / 'r'), str(tmp_path / 'd'), [], once=True,
           horario=True, teto_mb=3072, margem_mb=5120)
    assert vistos and vistos[0][esp.ENV_TETO] == '3072'
    assert vistos[0][esp.ENV_MARGEM] == '5120'
    vistos.clear()
    (tmp_path / 'r2').mkdir()
    m.main(str(tmp_path / 'r2'), str(tmp_path / 'd'), [], once=True,
           horario=True)
    assert vistos == [None]                               # legado


def test_espaco_suspende_sem_apagar(tmp_path):
    import engine.ops.backup_espaco as esp
    (tmp_path / 'backup-a.enc').write_bytes(b'x' * (2 * 1024 * 1024))
    r = esp.avalia([tmp_path], env={esp.ENV_TETO: '3'},
                   livre_bytes=10**12)
    assert r['estado'] == 'suspenso' and r['motivo'] == 'teto_de_backups'
    assert (tmp_path / 'backup-a.enc').exists()
    r = esp.avalia([tmp_path], env={esp.ENV_MARGEM: '5120'},
                   livre_bytes=1024 ** 3)
    assert r['estado'] == 'suspenso' and r['motivo'] == 'margem_de_disco_livre'
