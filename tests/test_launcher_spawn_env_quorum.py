"""O perfil do launcher pede quorum 5/8: o spawn do episodio DEVE levar
ODT_QUORUM_5DE8=1 no env do runner, mesmo se o ambiente do launcher
nao tiver a env (nunca depende do processo pai)."""
import pathlib

from scripts.launcher_demo_continuo import _spawn_default
from tests.test_launcher_demo_continuo import _cfg


def _env_do_spawn(tmp_path, monkeypatch, **kw):
    monkeypatch.delenv('ODT_QUORUM_5DE8', raising=False)
    cfg = _cfg(tmp_path, **kw)
    vistos = {}

    def run(argv, **k):
        vistos['env'] = dict(k['env'])
        return type('P', (), {'returncode': 0})()
    _spawn_default(cfg, 1_000_000, run=run)
    return vistos['env']


def test_spawn_leva_quorum_5de8_sem_depender_do_ambiente(tmp_path,
                                                         monkeypatch):
    env = _env_do_spawn(tmp_path, monkeypatch)
    assert env.get('ODT_QUORUM_5DE8') == '1'


def test_spawn_sobrescreve_quorum_do_ambiente_pai(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_QUORUM_5DE8', '0')
    cfg = _cfg(tmp_path)
    vistos = {}

    def run(argv, **k):
        vistos['env'] = dict(k['env'])
        return type('P', (), {'returncode': 0})()
    _spawn_default(cfg, 1_000_000, run=run)
    assert vistos['env']['ODT_QUORUM_5DE8'] == '1'


def test_spawn_sem_corte_nao_leva_env_de_corte(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_CORTE_DISPATCH_EPOCH', '123')
    env = _env_do_spawn(tmp_path, monkeypatch)
    assert 'ODT_CORTE_DISPATCH_EPOCH' not in env


def test_spawn_com_corte_leva_env_de_corte(tmp_path, monkeypatch):
    env = _env_do_spawn(tmp_path, monkeypatch, corte_epoch=1796011200.0)
    assert env['ODT_CORTE_DISPATCH_EPOCH'] == '1796011200'
