"""Preparatory local SQLite replay ledger, NOT WIRED and not a hosted relay.
Only same-file local processes/restarts are covered. A valid old-file restore,
file deletion/replacement, or disk rollback is outside the contract. No expiry,
eviction, or pruning. Capacity exhaustion fails closed and needs operator action.
"""
from __future__ import annotations
import hashlib
from engine.ops.linkguard import is_link
import re
import sqlite3
import threading
from pathlib import Path

NONCE_STORE_DB_NAME = 'nonce_store.sqlite'
METADATA_TABLE = 'nonce_store_meta'
NONCE_TABLE = 'nonces'
DEFAULT_CAPACITY = 100_000
MAX_CAPACITY = 1_000_000
BUSY_TIMEOUT_MS = 2000
MARKER = 724901
DEVICE_PATTERN = re.compile(r'[A-Za-z0-9_.-]{1,64}')
NONCE_HEX_PATTERN = re.compile(r'[0-9a-f]{64}')
META_SQL = 'CREATE TABLE nonce_store_meta (id INTEGER PRIMARY KEY CHECK(id=1), capacity INTEGER NOT NULL, version INTEGER NOT NULL, used INTEGER NOT NULL)'
NONCE_SQL = 'CREATE TABLE nonces (hash BLOB PRIMARY KEY NOT NULL CHECK(length(hash)=32))'

class NonceStoreError(RuntimeError):
    """Fixed, non-sensitive error. Caller must not accept a failed claim."""

class NonceStore:
    """Local durable claims. No secrets/raw device/raw nonce stored.
    BEGIN IMMEDIATE serializes separate connections/processes. Every successful
    claim commits with synchronous=FULL before returning. SQLite busy waits are
    bounded; filesystem, OS scheduling and thread locks have no hard deadline.
    Schema/count checks catch accidental partial loss, not malicious DB editing.
    """
    def __init__(self, db_path: str | Path, capacity: int = DEFAULT_CAPACITY):
        if type(capacity) is not int or not 1 <= capacity <= MAX_CAPACITY:
            raise NonceStoreError('invalid_capacity')
        self._lock = threading.Lock()
        self._conn = None
        self._capacity = capacity
        try:
            self._db_path = Path(db_path)
            if self._db_path.name != NONCE_STORE_DB_NAME or is_link(self._db_path):
                raise NonceStoreError('invalid_store_path')
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self._db_path, timeout=BUSY_TIMEOUT_MS/1000, check_same_thread=False)
            if self._conn.execute('PRAGMA journal_mode=WAL').fetchone()[0] != 'wal':
                raise NonceStoreError('invalid_store_state')
            self._conn.execute('PRAGMA synchronous=FULL')
            self._conn.execute('BEGIN IMMEDIATE')
            marker = self._conn.execute('PRAGMA user_version').fetchone()[0]
            tables = self._conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall()
            if marker == 0 and not tables:
                self._conn.execute(META_SQL)
                self._conn.execute(NONCE_SQL)
                self._conn.execute('INSERT INTO nonce_store_meta VALUES (1, ?, 1, 0)', (capacity,))
                self._conn.execute(f'PRAGMA user_version={MARKER}')
            self._validate_state()
            self._conn.commit()
        except Exception:
            if self._conn is not None:
                try: self._conn.close()
                except Exception: pass
                self._conn = None
            raise NonceStoreError('store_init_failed') from None

    @property
    def capacity(self): return self._capacity

    def _validate_state(self):
        conn = self._conn
        if conn is None: raise NonceStoreError('store_closed')
        if conn.execute('PRAGMA user_version').fetchone()[0] != MARKER:
            raise NonceStoreError('invalid_store_state')
        tables = dict(conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall())
        if tables != {METADATA_TABLE:META_SQL, NONCE_TABLE:NONCE_SQL}:
            raise NonceStoreError('invalid_store_state')
        if conn.execute("SELECT count(*) FROM sqlite_master WHERE type IN ('trigger','view')").fetchone()[0]:
            raise NonceStoreError('invalid_store_state')
        rows = conn.execute('SELECT id, capacity, version, used FROM nonce_store_meta').fetchall()
        if len(rows)!=1: raise NonceStoreError('invalid_store_state')
        id, capacity, version, used = rows[0]
        if any(type(x) is not int for x in rows[0]) or (id,capacity,version)!=(1,self._capacity,1) or not 0<=used<=capacity:
            raise NonceStoreError('invalid_store_state')
        count, bad = conn.execute("SELECT count(*), coalesce(sum(typeof(hash)!='blob' OR length(hash)!=32),0) FROM nonces").fetchone()
        if count != used or bad:
            raise NonceStoreError('invalid_store_state')
        return used

    @staticmethod
    def _make_hash(device, nonce_hex):
        return hashlib.sha256(device.encode('ascii') + b'\0' + bytes.fromhex(nonce_hex)).digest()

    def claim_nonce(self, device: str, nonce_hex: str) -> bool:
        if type(device) is not str or DEVICE_PATTERN.fullmatch(device) is None or type(nonce_hex) is not str or NONCE_HEX_PATTERN.fullmatch(nonce_hex) is None:
            raise NonceStoreError('invalid_input')
        digest = self._make_hash(device,nonce_hex)
        with self._lock:
            if self._conn is None: raise NonceStoreError('store_closed')
            try:
                self._conn.execute('BEGIN IMMEDIATE')
                used = self._validate_state()
                if self._conn.execute('SELECT 1 FROM nonces WHERE hash=?',(digest,)).fetchone() or used>=self._capacity:
                    self._conn.rollback()
                    return False
                self._conn.execute('INSERT INTO nonces VALUES (?)',(digest,))
                self._conn.execute('UPDATE nonce_store_meta SET used=used+1 WHERE id=1')
                self._conn.commit()
                return True
            except Exception:
                try: self._conn.rollback()
                except Exception: pass
                raise NonceStoreError('store_write_failed') from None

    @property
    def count(self):
        with self._lock:
            if self._conn is None: raise NonceStoreError('store_closed')
            try:
                self._conn.execute('BEGIN')
                used=self._validate_state()
                self._conn.rollback()
                return used
            except Exception:
                try: self._conn.rollback()
                except Exception: pass
                raise NonceStoreError('store_read_failed') from None

    def close(self):
        with self._lock:
            if self._conn is not None:
                try: self._conn.close()
                except Exception: pass
                finally: self._conn=None


def create_nonce_store(project_root: str | Path, capacity: int = DEFAULT_CAPACITY):
    try:
        root=Path(project_root).resolve()
        if is_link(root/'data'): raise ValueError()
    except Exception:
        raise NonceStoreError('invalid_store_path') from None
    return NonceStore(root/'data'/NONCE_STORE_DB_NAME,capacity)
