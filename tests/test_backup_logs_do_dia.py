"""backup_fontes: logs do dia entram (24 h), sem segredo, sem symlink, no limite."""
import base64
import json
import os

import pytest
import time
import zlib

from engine.ops import backup_fontes as BF


def _lidos(stage):
    out = {}
    for f in stage.glob('bundle-logs-*.ndjson'):
        for ln in f.read_text('ascii').splitlines():
            d = json.loads(ln)
            out[d['rel']] = zlib.decompress(base64.b64decode(d['b64']))
    return out


def test_logs_do_dia_entram_e_antigos_ou_sensiveis_nao(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_BACKUP_LOGS', '1')
    w = tmp_path / 'work'
    (w / 'logs').mkdir(parents=True)
    agora = time.time()
    (w / 'exec.log').write_text('linha')
    (w / 'logs' / 'runner.jsonl').write_text('{"a":1}')
    velho = w / 'velho.log'
    velho.write_text('x')
    os.utime(velho, (agora - 3 * 86400,) * 2)
    (w / 'token.log').write_text('segredo')
    (w / 'votes-20261128.jsonl').write_text('v')
    (w / 'foto.png').write_text('x')
    root = tmp_path / 'root'
    root.mkdir()
    prep = BF.prepara_fontes(w, root, agora=int(agora))
    lidos = _lidos(prep['stage'])
    assert lidos == {'exec.log': b'linha', 'logs/runner.jsonl': b'{"a":1}'}
    mot = {e['rel']: e['motivo'] for e in prep['excluidos']}
    assert mot.get('token.log') == 'nome_sensivel'
    assert 'velho.log' not in mot and 'foto.png' not in mot


def test_logs_symlink_e_grande_sao_excluidos(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_BACKUP_LOGS', '1')
    w = tmp_path / 'work'
    w.mkdir()
    (w / 'alvo.txt').write_text('x')
    try:
        os.symlink(w / 'alvo.txt', w / 'ln.log')
    except OSError as e:
        # Windows nao-admin: WinError 1314 (sem privilegio). A invariante e coberta
        # sem symlink real em tests/test_symlink_sem_privilegio.py.
        if getattr(e, 'winerror', None) != 1314:
            raise
        pytest.skip('symlink sem privilegio (WinError 1314); ver test_symlink_sem_privilegio.py')
    (w / 'grande.log').write_text('x' * 50)
    monkeypatch.setattr(BF, 'LOGS_MAX_BYTES', 10)
    root = tmp_path / 'root'
    root.mkdir()
    prep = BF.prepara_fontes(w, root, agora=int(time.time()))
    mot = {e['rel']: e['motivo'] for e in prep['excluidos']}
    assert mot['ln.log'] == 'nao_regular' and mot['grande.log'] == 'acima_do_limite'
    assert 'ln.log' not in _lidos(prep['stage'])


def test_padrao_sem_flag_nao_inclui_logs(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_BACKUP_LOGS', raising=False)
    w = tmp_path / 'work'
    w.mkdir()
    (w / 'exec.log').write_text('x')
    root = tmp_path / 'root'
    root.mkdir()
    prep = BF.prepara_fontes(w, root, agora=int(time.time()))
    assert _lidos(prep['stage']) == {} and prep['excluidos'] == []
