"""Bounded subprocess regressions: a broken lock must never hang pytest."""
import os
from pathlib import Path
import subprocess
import sys
import pytest

CHILD = r'''
import gc, sys, threading, weakref
from engine.data import agent_selection_runtime as m
if sys.argv[1] == 'old': m._ACTIVE_LOCK = threading.Lock()
class Owner: pass
key = ('finalizer-reentrant-regression', 'demo-fixture')
m._ACTIVE_ROUNDS.add(key)
owner = Owner()
owner.cycle = owner
fin = weakref.finalize(owner, m._release_round, key)
del owner
with m._ACTIVE_LOCK:
    # Actual cyclic GC invokes a weakref finalizer synchronously on this thread.
    gc.collect()
    assert not fin.alive
    assert key not in m._ACTIVE_ROUNDS
assert m._ACTIVE_LOCK.acquire(timeout=.2)
m._ACTIVE_LOCK.release()
print('gc-finalizer-returned', flush=True)
'''

def child(mode):
    env = dict(os.environ, NUMBA_CACHE_DIR='/tmp/omnidayt-numba-finalizer-test')
    return subprocess.run([sys.executable,'-c',CHILD,mode],cwd=Path(__file__).resolve().parents[1],env=env,capture_output=True,text=True,timeout=4)

def test_old_nonreentrant_lock_reproduces_bounded_deadlock():
    # Negative control intentionally killed by subprocess timeout, not a worker kill.
    with pytest.raises(subprocess.TimeoutExpired):child('old')

def test_gc_finalizer_reentrant_under_registry_lock_completes():
    p=child('current')
    assert p.returncode==0,(p.stdout,p.stderr)
    assert 'gc-finalizer-returned' in p.stdout

def test_rlock_preserves_other_thread_exclusion_and_budget_tombstone():
    import threading
    from engine.data import agent_selection_runtime as m
    key=('finalizer-tombstone-regression','demo-fixture')
    sentinel=object()
    m._ROUND_BUDGETS[key]=sentinel
    m._ACTIVE_ROUNDS.add(key)
    entered=threading.Event()
    done=threading.Event()
    def worker():
        entered.set()
        m._release_round(key)
        done.set()
    with m._ACTIVE_LOCK:
        t=threading.Thread(target=worker,daemon=True)
        t.start()
        assert entered.wait(1)
        assert not done.wait(.05)
        assert key in m._ACTIVE_ROUNDS
    assert done.wait(1)
    t.join(1)
    assert not t.is_alive() and key not in m._ACTIVE_ROUNDS
    assert m._ROUND_BUDGETS[key] is sentinel
    # Test isolation only; production release never removes budget tombstones.
    del m._ROUND_BUDGETS[key]
