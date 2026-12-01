"""Tests for engine/bridge/nonce_store.py. PREPARATORY OFFLINE only."""
import concurrent.futures
import multiprocessing
import sqlite3
import time
import pytest
from engine.bridge import nonce_store as ns
from engine.bridge import https_transport as ht

KEY = b"k" * 32
DEVICE = "pc1"
VERSION = "1.0.0"


@pytest.fixture
def store(tmp_path):
    s = ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=100)
    yield s
    s.close()


def test_fresh_db_initialization(tmp_path):
    s = ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=50)
    assert s.capacity == 50
    assert s.count == 0
    s.close()


def test_claim_first_time_returns_true(store):
    assert store.claim_nonce("pc1", "a" * 64) is True
    assert store.count == 1


def test_claim_duplicate_returns_false(store):
    assert store.claim_nonce("pc1", "a" * 64) is True
    assert store.claim_nonce("pc1", "a" * 64) is False
    assert store.count == 1


def test_different_nonces_different_devices(store):
    assert store.claim_nonce("pc1", "a" * 64) is True
    assert store.claim_nonce("pc1", "b" * 64) is True
    assert store.claim_nonce("pc2", "a" * 64) is True
    assert store.count == 3


def test_capacity_rejects_new(store):
    # Fill to capacity
    for i in range(100):
        nonce = format(i, '064x')
        assert store.claim_nonce("pc1", nonce) is True
    assert store.count == 100
    # Next should be rejected
    assert store.claim_nonce("pc1", "f" * 64) is False
    assert store.count == 100


def test_invalid_device_rejected(store):
    with pytest.raises(ns.NonceStoreError, match="invalid_input"):
        store.claim_nonce("", "a" * 64)
    with pytest.raises(ns.NonceStoreError, match="invalid_input"):
        store.claim_nonce("pc@bad", "a" * 64)
    with pytest.raises(ns.NonceStoreError, match="invalid_input"):
        store.claim_nonce("x" * 65, "a" * 64)


def test_invalid_nonce_rejected(store):
    with pytest.raises(ns.NonceStoreError, match="invalid_input"):
        store.claim_nonce("pc1", "")
    with pytest.raises(ns.NonceStoreError, match="invalid_input"):
        store.claim_nonce("pc1", "g" * 64)
    with pytest.raises(ns.NonceStoreError, match="invalid_input"):
        store.claim_nonce("pc1", "A" * 64)  # uppercase
    with pytest.raises(ns.NonceStoreError, match="invalid_input"):
        store.claim_nonce("pc1", "a" * 63)  # too short


def test_restart_preserves_claims(store):
    assert store.claim_nonce("pc1", "a" * 64) is True
    path = store._db_path
    store.close()
    s2 = ns.NonceStore(path, capacity=100)
    try:
        assert s2.claim_nonce("pc1", "a" * 64) is False
        assert s2.count == 1
    finally:
        s2.close()


def test_capacity_mismatch_fails_closed(tmp_path):
    s1 = ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=50)
    s1.claim_nonce("pc1", "a" * 64)
    s1.close()
    with pytest.raises(ns.NonceStoreError, match="store_init_failed"):
        ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=100)


def test_missing_meta_table_fails_closed(tmp_path):
    s1 = ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=50)
    path = s1._db_path
    s1.close()
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE nonce_store_meta")
    with pytest.raises(ns.NonceStoreError, match="store_init_failed"):
        ns.NonceStore(path, capacity=50)


def test_missing_nonce_table_fails_closed(tmp_path):
    s1 = ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=50)
    path = s1._db_path
    s1.close()
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE nonces")
    with pytest.raises(ns.NonceStoreError, match="store_init_failed"):
        ns.NonceStore(path, capacity=50)


def test_malformed_meta_singleton_fails_closed(tmp_path):
    s1 = ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=50)
    path = s1._db_path
    s1.close()
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM nonce_store_meta")
    with pytest.raises(ns.NonceStoreError, match="store_init_failed"):
        ns.NonceStore(path, capacity=50)


def test_wrong_version_fails_closed(tmp_path):
    s1 = ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=50)
    path = s1._db_path
    s1.close()
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE nonce_store_meta SET version=2 WHERE id=1")
    with pytest.raises(ns.NonceStoreError, match="store_init_failed"):
        ns.NonceStore(path, capacity=50)


def test_count_exceeds_capacity_fails_closed(tmp_path):
    s1 = ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=50)
    path = s1._db_path
    s1.close()
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE nonce_store_meta SET used=51 WHERE id=1")
    with pytest.raises(ns.NonceStoreError, match="store_init_failed"):
        ns.NonceStore(path, capacity=50)


def test_schema_mismatch_fails_closed(tmp_path):
    s1 = ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=50)
    path = s1._db_path
    s1.close()
    with sqlite3.connect(path) as conn:
        conn.execute("ALTER TABLE nonces ADD COLUMN extra TEXT")
    with pytest.raises(ns.NonceStoreError, match="store_init_failed"):
        ns.NonceStore(path, capacity=50)


def test_symlink_rejected(tmp_path):
    target = tmp_path / "outside"
    target.mkdir()
    root = tmp_path / "project"
    root.mkdir()
    (root / "data").symlink_to(target, target_is_directory=True)
    with pytest.raises(ns.NonceStoreError, match="invalid_store_path"):
        ns.create_nonce_store(root)


def test_invalid_capacity_rejected(tmp_path):
    with pytest.raises(ns.NonceStoreError, match="invalid_capacity"):
        ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=0)
    with pytest.raises(ns.NonceStoreError, match="invalid_capacity"):
        ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=ns.MAX_CAPACITY + 1)


def test_closed_store_raises(store):
    store.close()
    with pytest.raises(ns.NonceStoreError, match="store_closed"):
        store.claim_nonce("pc1", "a" * 64)
    with pytest.raises(ns.NonceStoreError, match="store_closed"):
        _ = store.count


def test_no_secrets_in_errors(store):
    try:
        store.claim_nonce("pc1", "g" * 64)
    except ns.NonceStoreError as e:
        assert "PRIVATE" not in str(e)
        assert "SECRET" not in str(e)
        assert "g" * 64 not in str(e)


# Integration with verify_request_signature
def test_verify_valid_body_claimed_once(store):
    body = b'{"x":1}'
    headers = ht.make_test_request_headers('POST', '/api/pc/batch', body, KEY, DEVICE, VERSION,
        timestamp=1800000000, nonce=b'n' * 32)
    args = dict(method='POST', path='/api/pc/batch', timestamp=1800000000,
        nonce_hex=headers['X-Nonce'], bodyhash=headers['X-Body-Hash'],
        device=DEVICE, version=VERSION, signature=headers['X-Signature'],
        key=KEY, body=body, expected_device=DEVICE, expected_version=VERSION,
        claim_nonce=store.claim_nonce, now=1800000000)
    # First claim succeeds
    result = ht.verify_request_signature(**args)
    assert result['ok'] is True
    assert result['replay'] is False
    # Second claim fails (replay)
    result = ht.verify_request_signature(**args)
    assert result['ok'] is False
    assert result['reason'] == 'replay_or_full'
    assert result['replay'] is True


def test_invalid_auth_does_not_consume_nonce(store):
    body = b'{"x":1}'
    headers = ht.make_test_request_headers('POST', '/api/pc/batch', body, KEY, DEVICE, VERSION,
        timestamp=1800000000, nonce=b'n' * 32)
    # Bad signature
    args = dict(method='POST', path='/api/pc/batch', timestamp=1800000000,
        nonce_hex=headers['X-Nonce'], bodyhash=headers['X-Body-Hash'],
        device=DEVICE, version=VERSION, signature='f' * 64,
        key=KEY, body=body, expected_device=DEVICE, expected_version=VERSION,
        claim_nonce=store.claim_nonce, now=1800000000)
    result = ht.verify_request_signature(**args)
    assert result['ok'] is False
    assert result['reason'] == 'bad_signature'
    # Nonce should still be available
    result = ht.verify_request_signature(**{
        **args, 'signature': headers['X-Signature']
    })
    assert result['ok'] is True


def test_restart_duplicate_rejected(store):
    body = b'{"x":1}'
    headers = ht.make_test_request_headers('POST', '/api/pc/batch', body, KEY, DEVICE, VERSION,
        timestamp=1800000000, nonce=b'n' * 32)
    args = dict(method='POST', path='/api/pc/batch', timestamp=1800000000,
        nonce_hex=headers['X-Nonce'], bodyhash=headers['X-Body-Hash'],
        device=DEVICE, version=VERSION, signature=headers['X-Signature'],
        key=KEY, body=body, expected_device=DEVICE, expected_version=VERSION,
        claim_nonce=store.claim_nonce, now=1800000000)
    # Claim once
    assert ht.verify_request_signature(**args)['ok'] is True
    path = store._db_path
    store.close()
    # Restart with new store instance
    s2 = ns.NonceStore(path, capacity=100)
    try:
        args2 = {**args, 'claim_nonce': s2.claim_nonce}
        assert ht.verify_request_signature(**args2)['ok'] is False
        assert ht.verify_request_signature(**args2)['reason'] == 'replay_or_full'
    finally:
        s2.close()


def test_thread_contention_exactly_one_true(store):
    import threading
    results = []
    barrier = threading.Barrier(20)

    def worker():
        body = b'{"x":1}'
        headers = ht.make_test_request_headers('POST', '/api/pc/batch', body, KEY, DEVICE, VERSION,
            timestamp=1800000000, nonce=b'n' * 32)
        args = dict(method='POST', path='/api/pc/batch', timestamp=1800000000,
            nonce_hex=headers['X-Nonce'], bodyhash=headers['X-Body-Hash'],
            device=DEVICE, version=VERSION, signature=headers['X-Signature'],
            key=KEY, body=body, expected_device=DEVICE, expected_version=VERSION,
            claim_nonce=store.claim_nonce, now=1800000000)
        barrier.wait()
        results.append(ht.verify_request_signature(**args)['ok'])

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(results) == 1


def _worker_claim(db_path, capacity, nonce_hex, out_queue):
    s = ns.NonceStore(db_path, capacity=capacity)
    try:
        out_queue.put(s.claim_nonce("pc1", nonce_hex))
    finally:
        s.close()


def test_multiprocess_contention_exactly_one_true(tmp_path):
    db_path = tmp_path / ns.NONCE_STORE_DB_NAME
    s = ns.NonceStore(db_path, capacity=100)
    s.close()
    ctx = multiprocessing.get_context('spawn')
    out_queue = ctx.Queue()
    procs = []
    nonce = "a" * 64
    for _ in range(12):
        p = ctx.Process(target=_worker_claim, args=(str(db_path), 100, nonce, out_queue))
        procs.append(p)
        p.start()
    results = []
    for _ in range(12):
        results.append(out_queue.get(timeout=15))
    for p in procs:
        p.join(timeout=5)
    assert sum(results) == 1


def test_corrupt_schema_fail_closed(tmp_path):
    s1 = ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=50)
    path = s1._db_path
    s1.close()
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE nonces")
    with pytest.raises(ns.NonceStoreError):
        ns.NonceStore(path, capacity=50)


def test_fresh_empty_file_is_allowed(tmp_path):
    path = tmp_path / ns.NONCE_STORE_DB_NAME
    path.touch()
    s=ns.NonceStore(path,capacity=50)
    assert s.count==0
    s.close()
def test_capacity_zero_rejected(tmp_path):
    with pytest.raises(ns.NonceStoreError):
        ns.NonceStore(tmp_path / ns.NONCE_STORE_DB_NAME, capacity=0)


def test_full_capacity_does_not_evict_existing(store):
    for i in range(100):
        assert store.claim_nonce("pc1", format(i, '064x')) is True
    assert store.count == 100
    # Existing nonce still claimed
    assert store.claim_nonce("pc1", "0" * 64) is False
    # New nonce rejected
    assert store.claim_nonce("pc1", "f" * 64) is False
    assert store.count == 100


def test_claim_error_fail_closed(store):
    def bad_claim(device, nonce):
        raise RuntimeError("SECRET")
    body = b'{"x":1}'
    headers = ht.make_test_request_headers('POST', '/api/pc/batch', body, KEY, DEVICE, VERSION,
        timestamp=1800000000, nonce=b'n' * 32)
    args = dict(method='POST', path='/api/pc/batch', timestamp=1800000000,
        nonce_hex=headers['X-Nonce'], bodyhash=headers['X-Body-Hash'],
        device=DEVICE, version=VERSION, signature=headers['X-Signature'],
        key=KEY, body=body, expected_device=DEVICE, expected_version=VERSION,
        claim_nonce=bad_claim, now=1800000000)
    result = ht.verify_request_signature(**args)
    assert result['ok'] is False
    assert result['reason'] == 'invalid_auth'


@pytest.mark.parametrize('mutation',[
    'DROP TABLE nonce_store_meta',
    'DROP TABLE nonces',
    'DELETE FROM nonce_store_meta',
    'DELETE FROM nonces',
    'UPDATE nonce_store_meta SET used=0',
    'PRAGMA user_version=0',
    'ALTER TABLE nonces ADD COLUMN unexpected TEXT',
])
def test_partial_loss_detected_at_open_and_claim(tmp_path,mutation):
    path=tmp_path/ns.NONCE_STORE_DB_NAME
    s=ns.NonceStore(path,capacity=10)
    assert s.claim_nonce('pc1','a'*64)
    with sqlite3.connect(path) as c: c.execute(mutation)
    with pytest.raises(ns.NonceStoreError,match='store_write_failed'):
        s.claim_nonce('pc1','b'*64)
    with pytest.raises(ns.NonceStoreError,match='store_read_failed'): _=s.count
    s.close()
    with pytest.raises(ns.NonceStoreError,match='store_init_failed'):
        ns.NonceStore(path,capacity=10)


def test_both_tables_missing_marker_blocks_reset(tmp_path):
    path=tmp_path/ns.NONCE_STORE_DB_NAME
    s=ns.NonceStore(path,capacity=10);s.close()
    with sqlite3.connect(path) as c:
        c.execute('DROP TABLE nonces');c.execute('DROP TABLE nonce_store_meta')
    with pytest.raises(ns.NonceStoreError): ns.NonceStore(path,capacity=10)


def test_hash_only_data_and_durability(tmp_path):
    path=tmp_path/ns.NONCE_STORE_DB_NAME
    s=ns.NonceStore(path,capacity=10)
    s.claim_nonce('my-device','abcdefff'*8)
    assert s._conn.execute('PRAGMA synchronous').fetchone()[0]==2
    assert s._conn.execute('PRAGMA journal_mode').fetchone()[0]=='wal'
    s.close()
    with sqlite3.connect(path) as c:
        row=c.execute('SELECT * FROM nonces').fetchone()
        assert len(row)==1 and type(row[0]) is bytes and len(row[0])==32


@pytest.mark.parametrize('bad',[True,False,1.0,0,-1,None,'10',1000001])
def test_capacity_strict(bad,tmp_path):
    with pytest.raises(ns.NonceStoreError): ns.NonceStore(tmp_path/ns.NONCE_STORE_DB_NAME,capacity=bad)


@pytest.mark.parametrize('device,nonce',[(True,'a'*64),('pc1',True),('pc1','a'*64+'\n'),('pc1\n','a'*64),(None,'a'*64),('pc1',None)])
def test_exact_inputs(store,device,nonce):
    with pytest.raises(ns.NonceStoreError): store.claim_nonce(device,nonce)
    assert store.count==0


def test_locked_sqlite_fails_closed(tmp_path):
    path=tmp_path/ns.NONCE_STORE_DB_NAME
    s=ns.NonceStore(path,capacity=10)
    with sqlite3.connect(path) as c:
        c.execute('BEGIN IMMEDIATE')
        with pytest.raises(ns.NonceStoreError,match='store_write_failed'):
            s.claim_nonce('pc1','a'*64)
        c.rollback()
    assert s.count==0
    assert s.claim_nonce('pc1','a'*64)
    s.close()


def test_missing_constraints_not_accepted(tmp_path):
    path=tmp_path/ns.NONCE_STORE_DB_NAME
    s=ns.NonceStore(path,capacity=10);s.close()
    with sqlite3.connect(path) as c:
        c.execute('DROP TABLE nonces')
        c.execute('CREATE TABLE nonces (hash BLOB)')
    with pytest.raises(ns.NonceStoreError): ns.NonceStore(path,capacity=10)


def test_bad_hash_detected_live(tmp_path):
    path=tmp_path/ns.NONCE_STORE_DB_NAME
    s=ns.NonceStore(path,capacity=10)
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO nonces VALUES (?)",('x'*32,))
        c.execute('UPDATE nonce_store_meta SET used=1')
    with pytest.raises(ns.NonceStoreError): s.claim_nonce('pc1','a'*64)
    s.close()
