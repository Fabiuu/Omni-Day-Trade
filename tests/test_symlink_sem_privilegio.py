"""Invariante 'link nao entra no backup / manifesto' sem exigir privilegio (pacote 3 wip25).
Windows nao-admin nao cria symlink (WinError 1314), mas cria junction (pasta) com
_winapi.CreateJunction. Symlink de ARQUIVO so existe com privilegio: esse caso tem
skipif explicito abaixo, e a mesma logica e provada com is_symlink simulado."""
import os
import sys
import time
from pathlib import Path

import pytest

from engine.ops import backup_fontes as BF
from engine.ops.linkguard import is_link
from portable import windows_manifest as m

WIN = sys.platform == 'win32'


def _cria_link_de_pasta(link, alvo):
    """junction no Windows (sem privilegio), symlink de pasta no resto."""
    if WIN:
        import _winapi
        _winapi.CreateJunction(str(alvo), str(link))
    else:
        os.symlink(alvo, link, target_is_directory=True)


def _pode_symlink_de_arquivo(tmp_path):
    a = tmp_path / '_a'
    a.write_text('x')
    try:
        os.symlink(a, tmp_path / '_l')
    except OSError as e:
        if getattr(e, 'winerror', None) == 1314 or WIN:
            return False
        raise
    return True


def test_linkguard_pega_link_de_pasta_real(tmp_path):
    (tmp_path / 'alvo').mkdir()
    _cria_link_de_pasta(tmp_path / 'lnk', tmp_path / 'alvo')
    assert is_link(tmp_path / 'lnk')
    assert not is_link(tmp_path / 'alvo')


def test_backup_nao_arquiva_link_de_pasta_com_nome_de_log(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_BACKUP_LOGS', '1')
    w = tmp_path / 'work'
    w.mkdir()
    (w / 'alvo').mkdir()
    (w / 'alvo' / 'dentro.txt').write_text('x')
    _cria_link_de_pasta(w / 'ln.log', w / 'alvo')
    root = tmp_path / 'root'
    root.mkdir()
    prep = BF.prepara_fontes(w, root, agora=int(time.time()))
    rels = [p.relative_to(prep['stage']).as_posix() for p in Path(prep['stage']).rglob('*')]
    assert not any(r.startswith('ln.log') for r in rels)
    assert not any(r.endswith('dentro.txt') for r in rels)


def test_backup_exclui_link_de_arquivo_simulado(tmp_path, monkeypatch):
    """Mesma invariante do teste com symlink real, sem criar symlink."""
    monkeypatch.setenv('ODT_BACKUP_LOGS', '1')
    w = tmp_path / 'work'
    w.mkdir()
    (w / 'ln.log').write_text('x')
    (w / 'ok.log').write_text('y')
    orig = Path.is_symlink
    monkeypatch.setattr(Path, 'is_symlink',
                        lambda self: self.name == 'ln.log' or orig(self))
    root = tmp_path / 'root'
    root.mkdir()
    prep = BF.prepara_fontes(w, root, agora=int(time.time()))
    mot = {e['rel']: e['motivo'] for e in prep['excluidos']}
    assert mot['ln.log'] == 'nao_regular' and 'ok.log' not in mot


def _tiny(tmp_path, monkeypatch):
    (tmp_path / 'entry.py').write_text('x=1\n')
    monkeypatch.setattr(m, 'ENTRYPOINTS', ('entry.py',))
    monkeypatch.setattr(m, 'DATA_FILES', ())
    return tmp_path


def test_manifesto_rejeita_symlink_simulado(tmp_path, monkeypatch):
    """Mesma invariante de test_symlink_source_rejected, sem symlink real."""
    root = _tiny(tmp_path, monkeypatch)
    orig = Path.is_symlink
    monkeypatch.setattr(Path, 'is_symlink',
                        lambda self: self.name == 'entry.py' or orig(self))
    with pytest.raises(ValueError, match='symlink'):
        m.plan_windows_sources(root)


def test_manifesto_rejeita_symlink_de_arquivo_real(tmp_path, monkeypatch):
    if not _pode_symlink_de_arquivo(tmp_path):
        pytest.skip('Windows sem privilegio de symlink de ARQUIVO (WinError 1314); '
                    'junction so cobre pasta; coberto por _simulado acima')
    root = _tiny(tmp_path, monkeypatch)
    (root / 'target.py').write_text('x=2\n')
    (root / 'entry.py').unlink()
    (root / 'entry.py').symlink_to(root / 'target.py')
    with pytest.raises(ValueError, match='symlink'):
        m.plan_windows_sources(root)


def test_harness_so_loopback_externo_segue_proibido(monkeypatch):
    import socket
    import tests.test_sources_runner_direto as t
    gen = t.no_net.__wrapped__ if hasattr(t.no_net, '__wrapped__') else None
    assert gen is not None
    gen(monkeypatch)
    s = socket.socket()
    try:
        for host in ('8.8.8.8', 'example.com', '10.0.0.1'):
            with pytest.raises(AssertionError, match='rede proibida'):
                s.connect((host, 80))
        with pytest.raises(AssertionError, match='rede proibida'):
            socket.create_connection(('127.0.0.1', 9))
        # loopback chega ao connect real (recusado/refused, nao 'rede proibida')
        with pytest.raises(OSError):
            s.connect(('127.0.0.1', 1))
    finally:
        s.close()
