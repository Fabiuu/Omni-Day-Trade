"""Guarda de espaco do backup: sem as envs = legado; limite = suspende so
novos backups, avisa, nunca apaga. Local Linux; Windows nao provado."""
import importlib.util
from pathlib import Path

from engine.ops import backup_espaco as be

RAIZ = Path(__file__).resolve().parents[1]
T = 1_800_000_000
H = 3600
MB = 1024 * 1024


def _rbd():
    spec = importlib.util.spec_from_file_location(
        'rbd_esp', RAIZ / 'scripts' / 'run_backup_daily.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _mk(pasta, n, mb):
    pasta.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        (pasta / ('backup-%d.enc' % (100 + i))).write_bytes(b'x' * (mb * MB))
        (pasta / ('backup-%d.manifest.json' % (100 + i))).write_text('{}')


def test_sem_envs_desligado(tmp_path):
    _mk(tmp_path / 'b', 3, 1)
    assert be.avalia([tmp_path / 'b'], env={})['estado'] == 'desligado'
    assert be.avalia([tmp_path / 'b'], env={be.ENV_TETO: 'x'})['estado'] == 'desligado'
    assert be.avalia([tmp_path / 'b'], env={be.ENV_TETO: '0'})['estado'] == 'desligado'


def test_ok_aviso_suspenso_por_teto(tmp_path):
    b = tmp_path / 'b'
    _mk(b, 3, 1)  # usado ~3 MB, proximo 1 MB
    assert be.avalia([b], env={be.ENV_TETO: '100'}, livre_bytes=10**12)['estado'] == 'ok'
    assert be.avalia([b], env={be.ENV_TETO: '4.5'}, livre_bytes=10**12)['estado'] == 'aviso'
    r = be.avalia([b], env={be.ENV_TETO: '3.5'}, livre_bytes=10**12)
    assert r['estado'] == 'suspenso' and r['motivo'] == 'teto_de_backups'


def test_suspenso_por_margem_de_disco(tmp_path):
    b = tmp_path / 'b'
    _mk(b, 1, 2)
    r = be.avalia([b], env={be.ENV_MARGEM: '1000'}, livre_bytes=1001 * MB)
    assert r['estado'] == 'suspenso' and r['motivo'] == 'margem_de_disco_livre'
    r = be.avalia([b], env={be.ENV_MARGEM: '1000'}, livre_bytes=5000 * MB)
    assert r['estado'] == 'ok'


def test_soma_as_duas_pastas_e_ignora_outros_arquivos(tmp_path):
    a, d = tmp_path / 'a', tmp_path / 'd'
    _mk(a, 1, 1)
    _mk(d, 1, 1)
    (a / 'outro.bin').write_bytes(b'x' * (50 * MB))
    r = be.avalia([a, d], env={be.ENV_TETO: '100'}, livre_bytes=10**12)
    assert 1.9 < r['usado_mb'] < 2.1


def _roda(tmp_path, monkeypatch, env):
    rbd = _rbd()
    chamadas = []
    monkeypatch.setattr(rbd, 'run_backup',
                        lambda *a, **k: chamadas.append(1) or {
                            'destination': 'drive_api', 'sent': True})
    monkeypatch.setattr(rbd.time, 'time', lambda: T - (T % H) + 5)
    root, drive, work = (tmp_path / n for n in ('r', 'd', 'w'))
    for d in (root, drive, work):
        d.mkdir()
    _mk(root / 'backups', 3, 1)
    for k in (be.ENV_TETO, be.ENV_MARGEM):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    rbd.main(str(root), str(drive), [], once=True, work_root=str(work),
             work_dbs=[], horario=True)
    return chamadas, root, work


def test_runner_sem_envs_roda_como_antes(tmp_path, monkeypatch):
    chamadas, root, _ = _roda(tmp_path, monkeypatch, {})
    assert len(chamadas) == 1
    assert (root / 'backups' / '.hourly_marker').exists()


def test_runner_suspenso_nao_roda_nao_marca_nao_apaga(tmp_path, monkeypatch):
    chamadas, root, work = _roda(tmp_path, monkeypatch, {be.ENV_TETO: '3.5'})
    assert chamadas == []
    assert not (root / 'backups' / '.hourly_marker').exists()
    assert len(list((root / 'backups').glob('backup-*'))) == 6  # nada apagado
    from engine.ops import backup_status
    assert backup_status.ler(work)['erro_classe'] == 'BackupEspacoSuspenso'
