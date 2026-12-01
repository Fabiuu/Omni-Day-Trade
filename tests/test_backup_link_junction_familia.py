"""F1 (backup) usa linkguard: junction (simulada via os.path.isjunction) conta como link."""
import os
import time

from engine.ops import backup_fontes as BF
from tests.test_backup_logs_do_dia import _lidos


def test_pasta_logs_junction_nao_e_arquivada(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_BACKUP_LOGS', '1')
    w = tmp_path / 'work'
    (w / 'logs').mkdir(parents=True)
    (w / 'logs' / 'a.log').write_text('x')
    (w / 'logs' / 'a.log').touch()
    alvo = str(w / 'logs')
    monkeypatch.setattr(os.path, 'isjunction',
                        lambda p: str(p) == alvo, raising=False)
    root = tmp_path / 'root'
    root.mkdir()
    prep = BF.prepara_fontes(w, root, agora=int(time.time()))
    assert 'logs/a.log' not in _lidos(prep['stage'])


def test_votes_arquivo_normal_segue_arquivado(tmp_path, monkeypatch):
    w = tmp_path / 'work'
    w.mkdir()
    (w / 'votes-1.jsonl').write_text('{}\n')
    root = tmp_path / 'root'
    root.mkdir()
    prep = BF.prepara_fontes(w, root, agora=int(time.time()))
    assert 'votes-1.jsonl' not in {e['rel'] for e in prep['excluidos']}


def test_controle_sem_junction_logs_e_arquivado(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_BACKUP_LOGS', '1')
    w = tmp_path / 'work'
    (w / 'logs').mkdir(parents=True)
    (w / 'logs' / 'a.log').write_text('x')
    root = tmp_path / 'root'
    root.mkdir()
    prep = BF.prepara_fontes(w, root, agora=int(time.time()))
    assert 'logs/a.log' in _lidos(prep['stage'])
