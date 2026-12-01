"""Equivalente do test_run_backup_daily_registra_saude... para ambiente SEM
credencial OAuth do Drive (Linux de teste): o backup local e o status ficam
ok e a restauracao OK; o upload pendente aparece como ATENCAO no 'backup'
(upload_drive:oauth_pendente), nunca como FALHA. O teste antigo assume
credencial presente e nao foi alterado."""
import json

from engine.data import saude_fontes as SF
from tests.test_saude_backup import SENT, _daily


def test_sem_credencial_drive_backup_local_ok_upload_atencao(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    p = _daily(tmp_path, SENT, work)
    assert p.returncode == 0, p.stderr[-400:]
    r = SF.avalia(work, ('backup', 'backup_restauracao'))
    assert r['backup_restauracao']['estado'] == 'OK'
    assert r['backup']['estado'] in ('OK', 'ATENCAO')
    if r['backup']['estado'] == 'ATENCAO':
        assert r['backup']['erro'] == 'upload_drive:oauth_pendente'
    for f in work.rglob('*'):
        if f.is_file():
            assert SENT.encode() not in f.read_bytes()
    st = json.loads((work / 'backup-status.json').read_text())
    assert st['estado'] == 'ok' and SENT not in json.dumps(st)
