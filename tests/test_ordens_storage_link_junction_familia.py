"""F3 (ordens/storage) usa linkguard: raiz junction (simulada) e recusada."""
import os

import pytest

from engine.application.forex_demo_refusal_log import create_demo_refusal_log
from engine.storage.forex_demo_memory_json import save_memory_snapshot, snapshot_refusal_log
from engine.storage.forex_operation_store import OperationStore


def _snap():
    log = create_demo_refusal_log(enabled=True)
    log.record(reason='session_closed')
    return snapshot_refusal_log(log)


def test_memoria_recusa_raiz_junction(tmp_path, monkeypatch):
    monkeypatch.setattr(os.path, 'isjunction',
                        lambda p: str(p) == str(tmp_path), raising=False)
    with pytest.raises(ValueError, match='symlink_forbidden'):
        save_memory_snapshot(tmp_path, _snap())


def test_memoria_controle_raiz_normal_grava(tmp_path):
    assert save_memory_snapshot(tmp_path, _snap()).is_file()


def test_operation_store_recusa_raiz_junction(tmp_path, monkeypatch):
    monkeypatch.setattr(os.path, 'isjunction',
                        lambda p: str(p) == str(tmp_path), raising=False)
    with pytest.raises(ValueError, match='symlink_forbidden'):
        OperationStore(tmp_path).abrir()


def test_operation_store_controle_raiz_normal_abre(tmp_path):
    OperationStore(tmp_path).abrir()
