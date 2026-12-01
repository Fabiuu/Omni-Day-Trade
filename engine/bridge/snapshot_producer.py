"""Offline v4 snapshot builder. PREPARATORY NOT WIRED.

No collector, timer, broker, order or network. Inputs must be observed facts.
A durable logical stream boot survives process restart; explicit rotation retains
its global sequence so the existing batch consumer never sees a reset.
"""
from __future__ import annotations
import json
import math
import sqlite3
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from engine.bridge import contract, integration, telemetry
from engine.ops.linkguard import is_link

SNAPSHOT_PRODUCER_DB_NAME = "snapshot_producer.sqlite"
MAX_SEQ_PER_BOOT = 2_000_000_000
MAX_FACT_AGE_S = 30.0

class SnapshotProducerError(Exception):
    """Fixed, non-sensitive failure reason."""

class BootSeqStore:
    """SQLite-serialized allocation, FULL durability, no reset on corruption.

    Opening the same store resumes the logical stream. Explicit start_new_boot
    rotates its ID without resetting the global seq. Previously open handles
    then fail closed rather than rotate it back. Each successful allocation is
    committed before returning. Gaps after failed builds are safe and expected.
    """
    def __init__(self, db_path: str | Path):
        self._lock = threading.Lock()
        self._conn = None
        self._db_path = Path(db_path)
        try:
            if self._db_path.name != SNAPSHOT_PRODUCER_DB_NAME or is_link(self._db_path):
                raise SnapshotProducerError("invalid_store_path")
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self._db_path), timeout=2.0, check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=FULL")
            self._conn.execute("BEGIN IMMEDIATE")
            marker = self._conn.execute("PRAGMA user_version").fetchone()[0]
            if marker == 0:
                existing = self._conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
                if existing:
                    raise SnapshotProducerError("unrecognized_store")
                self._conn.execute("CREATE TABLE boot_seq (id INTEGER PRIMARY KEY CHECK(id=1), boot_id TEXT NOT NULL, seq INTEGER NOT NULL)")
                row = ("boot_" + uuid.uuid4().hex[:16], 0)
                self._conn.execute("INSERT INTO boot_seq VALUES (1,?,?)", row)
                self._conn.execute("PRAGMA user_version=1")
            elif marker == 1:
                # No CREATE/INSERT OR IGNORE here: a marked store missing its
                # table or singleton is corrupted, never a fresh stream.
                rows = self._conn.execute("SELECT boot_id, seq FROM boot_seq").fetchall()
                if len(rows) != 1:
                    raise SnapshotProducerError("invalid_store_state")
                row = rows[0]
            else:
                raise SnapshotProducerError("unrecognized_store")
            self._validate(row)
            self._conn.commit()
            self._boot_id, self._seq = row
        except Exception:
            self.close()
            raise SnapshotProducerError("store_init_failed") from None

    @staticmethod
    def _validate(row):
        if (row is None or type(row[0]) is not str
                or not telemetry.BOOT_ID_PATTERN.fullmatch(row[0])
                or type(row[1]) is not int or not 0 <= row[1] <= MAX_SEQ_PER_BOOT):
            raise SnapshotProducerError("invalid_store_state")

    def _allocate(self, rotate=False):
        with self._lock:
            if self._conn is None:
                raise SnapshotProducerError("store_closed")
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                row = self._conn.execute("SELECT boot_id, seq FROM boot_seq WHERE id=1").fetchone()
                self._validate(row)
                if row[0] != self._boot_id or row[1] < self._seq:
                    raise SnapshotProducerError("stream_changed")
                if row[1] >= MAX_SEQ_PER_BOOT:
                    raise SnapshotProducerError("sequence_exhausted")
                boot = "boot_" + uuid.uuid4().hex[:16] if rotate else row[0]
                seq = row[1] + 1
                self._conn.execute("UPDATE boot_seq SET boot_id=?, seq=? WHERE id=1", (boot, seq))
                self._conn.commit()
                self._boot_id, self._seq = boot, seq
                return boot, seq
            except Exception as exc:
                self._conn.rollback()
                reason = str(exc) if isinstance(exc, SnapshotProducerError) else "store_write_failed"
                raise SnapshotProducerError(reason) from None

    def start_new_boot(self):
        return self._allocate(rotate=True)

    def allocate_next_seq(self):
        return self._allocate()

    @property
    def current_boot_id(self):
        return self._boot_id

    @property
    def current_seq(self):
        return self._seq

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None

@dataclass(frozen=True)
class ObservedFacts:
    engine_state: str | None = None
    stop_all_active: bool | None = None
    uptime_s: int | None = None
    last_activity_age_s: float | None = None
    services: dict = field(default_factory=dict)
    cpu_pct: float | None = None
    ram_mb: int | None = None
    queue_pending: int | None = None
    ai_calls_today: int | None = None
    ai_calls_limit: int | None = None
    demo_entries: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    agents: list = field(default_factory=list)
    results: dict = field(default_factory=dict)
    results_origin: str | None = None
    sources: dict = field(default_factory=dict)
    stop: dict | None = None

@dataclass(frozen=True)
class AsOfClocks:
    now_wall: float
    now_mono: float
    observed_mono: float
    def __post_init__(self):
        for value in (self.now_wall, self.now_mono, self.observed_mono):
            try:
                ok = type(value) in (int, float) and math.isfinite(value) and value >= 0
            except OverflowError:
                ok = False
            if not ok:
                raise ValueError("invalid_clock")
        if self.now_wall <= 0 or self.observed_mono > self.now_mono:
            raise ValueError("invalid_clock")

class SnapshotProducer:
    """Validate an explicit acquired frame before allocating/publishing it.

    Missing sensors are omitted, engine defaults UNKNOWN. Acquisition age is
    now_mono - observed_mono, never uptime. Stale frames are rejected whole.
    There is no automatic extraction from raw providers or arbitrary databases.
    """
    def __init__(self, boot_seq_store, *, engine_version="unknown", config_version=0,
                 hmac_key=None, local_queue=None):
        self._store = boot_seq_store
        self._engine_version = engine_version
        self._config_version = config_version
        self._hmac_key = hmac_key
        self._local_queue = local_queue

    def build_snapshot(self, facts: ObservedFacts, clocks: AsOfClocks):
        if type(facts) is not ObservedFacts or type(clocks) is not AsOfClocks:
            raise SnapshotProducerError("invalid_input")
        # Validate the ORIGINAL frame before falsy omission or JSON copying.
        for name in ("services", "results", "sources"):
            if type(getattr(facts,name)) is not dict:
                raise SnapshotProducerError("invalid_snapshot")
        for name in ("demo_entries", "errors", "agents"):
            if type(getattr(facts,name)) is not list:
                raise SnapshotProducerError("invalid_snapshot")
        if facts.results_origin is not None and type(facts.results_origin) is not str:
            raise SnapshotProducerError("invalid_snapshot")
        def json_value(value):
            if value is None or type(value) in (str,bool,int):return
            if type(value) is float and math.isfinite(value):return
            if type(value) is list:
                for item in value:json_value(item)
                return
            if type(value) is dict and all(type(k) is str for k in value):
                for item in value.values():json_value(item)
                return
            raise ValueError()
        try:
            for value in vars(facts).values():json_value(value)
        except Exception:
            raise SnapshotProducerError("invalid_snapshot") from None
        if clocks.now_mono - clocks.observed_mono > MAX_FACT_AGE_S:
            raise SnapshotProducerError("stale_facts")
        if facts.results and facts.results_origin != "measured":
            raise SnapshotProducerError("unmeasured_results")
        # Deep-copy without default conversion, NaN or reference aliasing.
        try:
            s = {"engine_state": "UNKNOWN" if facts.engine_state is None else facts.engine_state,
                 "mode": "DEMO", "services": facts.services,
                 "pc": {}, "usage": {}, "demo_entries": facts.demo_entries,
                 "errors": facts.errors, "boot_id": self._store.current_boot_id,
                 "seq": 0, "acq_age_s": clocks.now_mono-clocks.observed_mono}
            for key in ("stop_all_active", "uptime_s", "last_activity_age_s", "stop"):
                value = getattr(facts, key)
                if value is not None:
                    s[key] = value
            for key in ("cpu_pct", "ram_mb", "queue_pending"):
                if getattr(facts, key) is not None:
                    s["pc"][key] = getattr(facts, key)
            for key in ("ai_calls_today", "ai_calls_limit"):
                if getattr(facts, key) is not None:
                    s["usage"][key] = getattr(facts, key)
            for key in ("agents", "results", "sources"):
                if getattr(facts, key):
                    s[key] = getattr(facts, key)
            s = json.loads(json.dumps(s, allow_nan=False))
            if telemetry.validate_snapshot(s, v4=True) is not None:
                raise ValueError()
        except Exception:
            raise SnapshotProducerError("invalid_snapshot") from None
        boot, seq = self._store.allocate_next_seq()
        s.update(boot_id=boot, seq=seq)
        if telemetry.validate_snapshot(s, v4=True) is not None:
            raise SnapshotProducerError("invalid_snapshot")
        return s

    def build_and_enqueue(self, facts, clocks, *, event_ts=None, sent_ts=None):
        if self._hmac_key is None or self._local_queue is None:
            raise SnapshotProducerError("key_and_queue_required")
        now = int(clocks.now_wall)
        event = now if event_ts is None else event_ts
        sent = now if sent_ts is None else sent_ts
        if (type(event) is not int or type(sent) is not int
                or not 0 < event <= sent <= now or now-event > MAX_FACT_AGE_S):
            raise SnapshotProducerError("invalid_batch_clock")
        snapshot = self.build_snapshot(facts, clocks)
        try:
            batch = contract.build_batch(seq=snapshot["seq"], events=[], key=self._hmac_key,
                event_ts=event, sent_ts=sent, engine_version=self._engine_version,
                config_version=self._config_version, heartbeat=True, snapshot=snapshot)
            result = integration.queue_batch(batch, self._hmac_key, self._local_queue, now=now)
        except Exception:
            raise SnapshotProducerError("enqueue_failed") from None
        return {"snapshot": snapshot, "queued": result}

    def close(self):
        self._store.close()

def create_boot_seq_store(project_root):
    root = Path(project_root).resolve()
    data = root / "data"
    if is_link(data):
        raise SnapshotProducerError("invalid_store_path")
    return BootSeqStore(data / SNAPSHOT_PRODUCER_DB_NAME)

def create_snapshot_producer(project_root, **kwargs):
    return SnapshotProducer(create_boot_seq_store(project_root), **kwargs)
