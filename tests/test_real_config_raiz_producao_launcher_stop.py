"""Pacote 5: prova que a raiz do real_config SEMPRE resolve no caminho de
producao. Sobe o stop_server pelo MESMO caminho do launcher
(_stop_server_sobe: processo filho -I -B com --work-root) SEM
OMNI_REAL_CONFIG_ROOT nem ODT_WORK_ROOT no ambiente, e usa nova_sessao(work_root)
como o launcher faz. PARAR TUDO tem de dar 200 com real_desativado True e o
real.json tem de ficar no work_root (nunca no cwd)."""
import json
import socket
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from engine.ops import real_config as rc
from scripts import launcher_demo_continuo as L

RAIZ = Path(__file__).resolve().parents[1]


def _porta():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_launcher_e_stop_server_resolvem_a_raiz_sem_env(tmp_path, monkeypatch):
    monkeypatch.delenv('OMNI_REAL_CONFIG_ROOT', raising=False)
    monkeypatch.delenv('ODT_WORK_ROOT', raising=False)
    work = tmp_path / 'work'
    work.mkdir()
    cwd = tmp_path / 'cwd'
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    cfg = SimpleNamespace(runner_root=str(RAIZ), work_root=str(work),
                          stop_port=_porta())
    # 1) launcher: sessao nova com a raiz explicita (falha = launcher nao sobe)
    sid = rc.nova_sessao(cfg.work_root)
    assert len(sid) >= 16 and (work / 'real-sessao.json').exists()
    # 2) REAL ligado de forma controlada no work_root, como a rota de ativacao
    rc.ativar(10.0, 50.0, 'pin-prod', root=cfg.work_root)
    assert (work / 'config' / 'real.json').exists()
    # 3) stop_server pelo caminho do launcher, ambiente limpo
    proc, erro = L._stop_server_sobe(cfg)
    try:
        assert erro is None and proc is not None
        req = urllib.request.Request(
            'http://127.0.0.1:%d/forex/demo/stop' % cfg.stop_port,
            method='POST', data=b'{}',
            headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=10) as r:
            corpo = json.loads(r.read())
            assert r.status == 200
        assert corpo['real_desativado'] is True
        assert (work / 'STOP_DONO').exists()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
    # o desligamento foi gravado no work_root e nada foi parar no cwd
    assert json.loads((work / 'config' / 'real.json').read_text())['real_ativo'] is False
    assert not any(cwd.iterdir())
