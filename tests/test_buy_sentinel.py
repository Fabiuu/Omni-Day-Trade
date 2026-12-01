"""Sentinela "sem caminho de compra" (ensaio caçador fase 0)."""
import sys
import types

from engine.ops import buy_sentinel as s


def test_child_env_so_allowlist():
    parent = {"PATH": "/bin", "HOME": "/h", "FOO_TOKEN": "valor-secreto",
              "DERIV_APP_ID": "1234", "LC_ALL": "C", "OUTRA": "x"}
    child = s.build_child_env(parent)
    assert set(child) == {"PATH", "HOME", "LC_ALL"}
    # valores de nomes sensíveis NUNCA copiados
    assert "valor-secreto" not in child.values()


def test_check_env_lista_so_nomes():
    env = {"MEU_TOKEN": "v1", "DERIV_KEY": "v2", "NORMAL": "v3"}
    bad = s.check_env(env)
    assert bad == ["DERIV_KEY", "MEU_TOKEN"]
    # retorna NOMES, nunca valores
    assert "v1" not in bad and "v2" not in bad


def test_check_env_limpo():
    assert s.check_env({"PATH": "/bin", "HOME": "/h"}) == []


def test_check_modules_loaded_detecta(monkeypatch):
    fake = types.ModuleType("engine.execution.fake")
    monkeypatch.setitem(sys.modules, "engine.execution.fake", fake)
    bad = s.check_modules_loaded()
    assert "engine.execution.fake" in bad
    monkeypatch.undo()
    assert "engine.execution.fake" not in s.check_modules_loaded()


def test_check_import_surface_repo_real_sem_violacoes(repo_root=None):
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    assert s.check_import_surface(str(root)) == []


def test_check_import_surface_arquivo_ausente(tmp_path):
    viol = s.check_import_surface(str(tmp_path))
    assert viol and all("arquivo ausente" in v for v in viol)


def test_block_network_e_canario():
    s.block_network()
    try:
        assert s.network_canary() is True
    finally:
        s.unblock_network()


def test_block_network_idempotente():
    s.block_network()
    try:
        s.block_network()
        assert s.network_canary() is True
    finally:
        s.unblock_network()
