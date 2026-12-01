"""http_fetchers usa o lock unico (engine.ops.filelock), sem LK_LOCK proprio."""
import threading

import pytest

import engine.ops.http_fetchers as hf
from engine.ops import filelock


def test_sem_lock_proprio_no_modulo():
    assert not hasattr(hf, '_lock_fd') and not hasattr(hf, '_unlock_fd')
    assert not hasattr(hf, 'msvcrt')


def test_spend_usa_file_lock_do_sistema(tmp_path, monkeypatch):
    vistos = []
    real = filelock.file_lock

    class _Espia(real):
        def __enter__(self):
            vistos.append(self.path)
            return super().__enter__()

    monkeypatch.setattr(hf, 'file_lock', _Espia)
    b = hf.CreditBudget(tmp_path / 'b.json', 5, clock=lambda: 1_794_088_800)
    assert b.spend(1) == 1
    assert b.remaining() == 4
    assert vistos and all(p.endswith('b.json.lock') for p in vistos)


def test_duas_threads_nao_perdem_gasto(tmp_path):
    b = hf.CreditBudget(tmp_path / 'b.json', 100, clock=lambda: 1_794_088_800)

    def gasta():
        for _ in range(10):
            b.spend(1)
    ts = [threading.Thread(target=gasta) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert b.remaining() == 60


def test_sem_mecanismo_de_lock_vira_lock_unavailable(tmp_path, monkeypatch):
    def _falha(path):
        raise filelock.FileLockError('lock_unavailable')

    class _Falha:
        def __init__(self, path):
            _falha(path)

    monkeypatch.setattr(hf, 'file_lock', _Falha)
    b = hf.CreditBudget(tmp_path / 'b.json', 5, clock=lambda: 1_794_088_800)
    with pytest.raises(hf.FetchError, match='lock_unavailable'):
        b.spend(1)
    with pytest.raises(hf.FetchError, match='lock_unavailable'):
        b.remaining()
