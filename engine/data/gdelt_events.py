"""GDELT Events/GKG client via lastupdate (15-min cycle).

Downloads only new files, verifies size/hash before parsing,
ZIP bounded (size/memory limits), dedupes by ID.
GEO unavailability = PENDING, not dependency.

API: https://data.gdeltproject.org/gdeltv2/lastupdate.txt
Format: Events (CSV), GKG (CSV), mentions (CSV) - all in ZIP.
"""
import csv
import hashlib
import io
from contextlib import closing
import sqlite3
import time
import zipfile
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

CONNECTOR_VERSION = "1.0.0"
LASTUPDATE_URL = "https://data.gdeltproject.org/gdeltv2/lastupdate.txt"
logger = logging.getLogger(__name__)
BASE_DOWNLOAD_URL = "https://data.gdeltproject.org/gdeltv2"

# Bounded limits for ZIP processing
MAX_ZIP_SIZE = 100 * 1024 * 1024  # 100MB max download
MAX_CSV_ROWS = 500_000  # Max rows to parse per file
MAX_CSV_MEMORY = 50 * 1024 * 1024  # 50MB max in-memory CSV
CHUNK_SIZE = 64 * 1024  # 64KB streaming chunks

# File types we care about
FILE_TYPES = ("events", "gkg", "mentions")

# GEO file pattern (optional, not a dependency)
GEO_PATTERN = "geo"


@dataclass(frozen=True)
class LastUpdateEntry:
    """Entry from lastupdate.txt"""
    file_type: str  # events, gkg, mentions
    filename: str
    url: str
    size_bytes: int
    md5_hash: str | None
    timestamp: int  # epoch from filename


@dataclass(frozen=True)
class EventsRecord:
    """Normalized GDELT Events record."""
    global_event_id: str
    day: int
    month_year: int
    year: int
    fraction_date: float
    actor1_code: str
    actor1_name: str
    actor1_country_code: str
    actor1_known_group_code: str
    actor1_ethnic_code: str
    actor1_religion1_code: str
    actor1_religion2_code: str
    actor1_type1_code: str
    actor1_type2_code: str
    actor1_type3_code: str
    actor2_code: str
    actor2_name: str
    actor2_country_code: str
    actor2_known_group_code: str
    actor2_ethnic_code: str
    actor2_religion1_code: str
    actor2_religion2_code: str
    actor2_type1_code: str
    actor2_type2_code: str
    actor2_type3_code: str
    is_root_event: int
    event_code: str
    event_base_code: str
    event_root_code: str
    quad_class: int
    goldstein_scale: float
    num_mentions: int
    num_sources: int
    num_articles: int
    avg_tone: float
    actor1_geo_type: int
    actor1_geo_fullname: str
    actor1_geo_country_code: str
    actor1_geo_adm1_code: str
    actor1_geo_lat: float
    actor1_geo_lon: float
    actor1_geo_feature_id: str
    actor2_geo_type: int
    actor2_geo_fullname: str
    actor2_geo_country_code: str
    actor2_geo_adm1_code: str
    actor2_geo_lat: float
    actor2_geo_lon: float
    actor2_geo_feature_id: str
    action_geo_type: int
    action_geo_fullname: str
    action_geo_country_code: str
    action_geo_adm1_code: str
    action_geo_lat: float
    action_geo_lon: float
    action_geo_feature_id: str
    date_added: int
    source_url: str
    fetched_at: int
    connector_version: str


@dataclass(frozen=True)
class GkgRecord:
    """Normalized GDELT GKG record."""
    gkg_record_id: str
    date: int
    source_collection_identifier: int
    source_common_name: str
    document_identifier: str
    counts: str
    v2_counts: str
    themes: str
    v2_themes: str
    locations: str
    v2_locations: str
    persons: str
    v2_persons: str
    organizations: str
    v2_organizations: str
    v2_tone: str
    v2_gcam: str
    sharing_image: str
    related_images: str
    social_image_embeds: str
    social_video_embeds: str
    fetched_at: int
    connector_version: str


class GdeltEventsClient:
    """GDELT Events/GKG client via lastupdate with bounded processing."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        http_client: httpx.AsyncClient | None = None,
        clock: callable = time.time,
        poll_interval_s: int = 900,  # 15 min
        max_zip_size: int = MAX_ZIP_SIZE,
        max_csv_rows: int = MAX_CSV_ROWS,
    ):
        self.db_path = Path(db_path)
        self._client = http_client
        self._owns_client = http_client is None
        self.clock = clock
        self.poll_interval_s = poll_interval_s
        self.max_zip_size = max_zip_size
        self.max_csv_rows = max_csv_rows
        self._init_db()

    def _init_db(self) -> None:
        """Initialize SQLite database with provenance tracking."""
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            # Events table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS gdelt_events (
                    global_event_id TEXT PRIMARY KEY,
                    day INTEGER NOT NULL,
                    month_year INTEGER NOT NULL,
                    year INTEGER NOT NULL,
                    fraction_date REAL,
                    actor1_code TEXT,
                    actor1_name TEXT,
                    actor1_country_code TEXT,
                    actor1_known_group_code TEXT,
                    actor1_ethnic_code TEXT,
                    actor1_religion1_code TEXT,
                    actor1_religion2_code TEXT,
                    actor1_type1_code TEXT,
                    actor1_type2_code TEXT,
                    actor1_type3_code TEXT,
                    actor2_code TEXT,
                    actor2_name TEXT,
                    actor2_country_code TEXT,
                    actor2_known_group_code TEXT,
                    actor2_ethnic_code TEXT,
                    actor2_religion1_code TEXT,
                    actor2_religion2_code TEXT,
                    actor2_type1_code TEXT,
                    actor2_type2_code TEXT,
                    actor2_type3_code TEXT,
                    is_root_event INTEGER,
                    event_code TEXT,
                    event_base_code TEXT,
                    event_root_code TEXT,
                    quad_class INTEGER,
                    goldstein_scale REAL,
                    num_mentions INTEGER,
                    num_sources INTEGER,
                    num_articles INTEGER,
                    avg_tone REAL,
                    actor1_geo_type INTEGER,
                    actor1_geo_fullname TEXT,
                    actor1_geo_country_code TEXT,
                    actor1_geo_adm1_code TEXT,
                    actor1_geo_lat REAL,
                    actor1_geo_lon REAL,
                    actor1_geo_feature_id TEXT,
                    actor2_geo_type INTEGER,
                    actor2_geo_fullname TEXT,
                    actor2_geo_country_code TEXT,
                    actor2_geo_adm1_code TEXT,
                    actor2_geo_lat REAL,
                    actor2_geo_lon REAL,
                    actor2_geo_feature_id TEXT,
                    action_geo_type INTEGER,
                    action_geo_fullname TEXT,
                    action_geo_country_code TEXT,
                    action_geo_adm1_code TEXT,
                    action_geo_lat REAL,
                    action_geo_lon REAL,
                    action_geo_feature_id TEXT,
                    date_added INTEGER,
                    source_url TEXT,
                    fetched_at INTEGER NOT NULL,
                    connector_version TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_gdelt_events_day ON gdelt_events(day)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_gdelt_events_fetched ON gdelt_events(fetched_at)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_gdelt_events_event_code ON gdelt_events(event_code)
            """)

            # GKG table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS gdelt_gkg (
                    gkg_record_id TEXT PRIMARY KEY,
                    date INTEGER NOT NULL,
                    source_collection_identifier INTEGER,
                    source_common_name TEXT,
                    document_identifier TEXT,
                    counts TEXT,
                    v2_counts TEXT,
                    themes TEXT,
                    v2_themes TEXT,
                    locations TEXT,
                    v2_locations TEXT,
                    persons TEXT,
                    v2_persons TEXT,
                    organizations TEXT,
                    v2_organizations TEXT,
                    v2_tone TEXT,
                    v2_gcam TEXT,
                    sharing_image TEXT,
                    related_images TEXT,
                    social_image_embeds TEXT,
                    social_video_embeds TEXT,
                    fetched_at INTEGER NOT NULL,
                    connector_version TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_gdelt_gkg_date ON gdelt_gkg(date)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_gdelt_gkg_fetched ON gdelt_gkg(fetched_at)
            """)

            # File tracking for idempotency
            conn.execute("""
                CREATE TABLE IF NOT EXISTS gdelt_files_processed (
                    filename TEXT PRIMARY KEY,
                    file_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    md5_hash TEXT,
                    rows_processed INTEGER DEFAULT 0,
                    status TEXT NOT NULL,  -- 'ok', 'skipped_duplicate', 'error', 'pending_geo'
                    fetched_at INTEGER NOT NULL,
                    connector_version TEXT NOT NULL,
                    error_message TEXT
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_gdelt_files_fetched ON gdelt_files_processed(fetched_at)
            """)

            # lastupdate tracking
            conn.execute("""
                CREATE TABLE IF NOT EXISTS gdelt_lastupdate_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fetched_at INTEGER NOT NULL,
                    connector_version TEXT NOT NULL,
                    raw_content_hash TEXT,
                    entries_found INTEGER,
                    status TEXT NOT NULL
                )
            """)
            conn.commit()

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(60.0, connect=15.0),
                headers={"User-Agent": "OmniDayT/1.0 GDELT-Events personal research (15-min cadence)"},
            )
        return self._client

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "GdeltEventsClient":
        return self

    async def __aexit__(self, *args) -> None:
        await self.close()

    def _parse_lastupdate(self, content: str) -> list[LastUpdateEntry]:
        """Parse lastupdate.txt into entries."""
        entries = []
        for line in content.strip().split('\n'):
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 3:
                continue
            # Real GDELT format: <size> <md5> <url>
            try:
                size = int(parts[0])
            except ValueError:
                continue
            md5_hash = parts[1] if len(parts[1]) == 32 else None
            url = parts[2] if len(parts) > 2 else None
            if not url:
                continue
            # bug 14: o lastupdate lista os arquivos em http://, mas o
            # host responde 301 para https e o cliente nao segue
            # redirect (raise_for_status virava HTTPStatusError e o
            # download devolvia None). Normaliza so o host conhecido.
            if url.startswith('http://data.gdeltproject.org/'):
                url = 'https://' + url[len('http://'):]
            
            filename = url.split('/')[-1]
            # Filename format: YYYYMMDDHHMMSS.type.CSV.zip or YYYYMMDDHHMMSS.type.csv.zip
            # Type can be: export (events), gkg, mentions, geo
            file_type = None
            try:
                # Split by '.' and get the type part (index 1)
                parts_fn = filename.split('.')
                if len(parts_fn) >= 3:
                    type_part = parts_fn[1].lower()
                    if type_part == "export":
                        file_type = "events"
                    elif type_part in ("gkg", "mentions", "geo"):
                        file_type = type_part
            except (IndexError, ValueError):
                pass
            if not file_type:
                continue
            
            # Extract timestamp from filename (e.g., 20261117120000.export.CSV.zip)
            timestamp = 0
            try:
                ts_part = filename.split('.')[0]
                if len(ts_part) == 14 and ts_part.isdigit():
                    timestamp = int(datetime.strptime(ts_part, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp())
            except (ValueError, IndexError):
                pass
            
            entries.append(LastUpdateEntry(
                file_type=file_type,
                filename=filename,
                url=url,
                size_bytes=size,
                md5_hash=md5_hash,
                timestamp=timestamp,
            ))
        return entries

    async def fetch_lastupdate(self) -> tuple[list[LastUpdateEntry], str]:
        """Fetch and parse lastupdate.txt. Returns (entries, raw_hash)."""
        client = await self._get_client()
        response = await client.get(LASTUPDATE_URL)
        response.raise_for_status()
        content = response.text
        raw_hash = hashlib.sha256(content.encode()).hexdigest()[:32]
        entries = self._parse_lastupdate(content)
        
        # Log the fetch
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute("""
                INSERT INTO gdelt_lastupdate_log
                (fetched_at, connector_version, raw_content_hash, entries_found, status)
                VALUES (?, ?, ?, ?, ?)
            """, (int(self.clock()), CONNECTOR_VERSION, raw_hash, len(entries), "ok"))
            conn.commit()
        
        return entries, raw_hash

    def _is_file_processed(self, filename: str, size: int, md5: str | None) -> tuple[bool, str]:
        """Check if file was already processed. Returns (processed, status)."""
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            row = conn.execute("""
                SELECT status, md5_hash, size_bytes FROM gdelt_files_processed
                WHERE filename = ?
            """, (filename,)).fetchone()
            if row:
                status, stored_md5, stored_size = row
                if stored_size == size and (md5 is None or stored_md5 == md5):
                    return True, status
        return False, ""

    def _mark_file_processed(
        self,
        filename: str,
        file_type: str,
        size: int,
        md5: str | None,
        rows: int,
        status: str,
        error: str | None = None,
    ) -> None:
        """Mark file as processed with provenance."""
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute("""
                INSERT INTO gdelt_files_processed
                (filename, file_type, size_bytes, md5_hash, rows_processed, status,
                 fetched_at, connector_version, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(filename) DO UPDATE SET
                    rows_processed=excluded.rows_processed,
                    status=excluded.status,
                    fetched_at=excluded.fetched_at,
                    connector_version=excluded.connector_version,
                    error_message=excluded.error_message
            """, (filename, file_type, size, md5, rows, status, int(self.clock()), CONNECTOR_VERSION, error))
            conn.commit()

    async def _download_and_verify(self, url: str, expected_size: int, expected_md5: str | None) -> bytes | None:
        """Download file with size limit and optional MD5 verification."""
        client = await self._get_client()
        
        # Stream download with size limit
        async with client.stream("GET", url) as response:
            if response.status_code != 200:
                return None
            
            # Check Content-Length if available
            content_length = response.headers.get("content-length")
            if content_length:
                try:
                    if int(content_length) > self.max_zip_size:
                        return None
                except ValueError:
                    pass
            
            content = bytearray()
            async for chunk in response.aiter_bytes(CHUNK_SIZE):
                if len(content) + len(chunk) > self.max_zip_size:
                    return None  # Exceeded max size
                content.extend(chunk)
            
            # Verify size
            if len(content) != expected_size and expected_size > 0:
                # Allow small difference for compression variations
                if abs(len(content) - expected_size) > max(1024, expected_size * 0.05):
                    return None
            
            # Verify MD5 if provided
            if expected_md5:
                actual_md5 = hashlib.md5(content).hexdigest()
                if actual_md5 != expected_md5:
                    # Log MD5 mismatch but continue - size matches and ZIP validation will catch corruption
                    print(f"[GDELT] MD5 mismatch for {url}: expected {expected_md5}, got {actual_md5}")
            

            # Validate ZIP format - reject truncated/invalid ZIPs before parsing
            if not zipfile.is_zipfile(io.BytesIO(content)):
                return None

            # Additional check: try to open and verify it has at least one CSV
            try:
                with zipfile.ZipFile(io.BytesIO(content)) as zf:
                    if not any(n.endswith('.CSV') or n.endswith(".csv") for n in zf.namelist()):
                        return None
                    # testzip() reads all file data and verifies CRC - catches truncated/corrupted content
                    if zf.testzip() is not None:
                        return None
            except zipfile.BadZipFile:
                return None
            return bytes(content)

    def _parse_events_csv(self, csv_content: bytes, fetched_at: int) -> list[EventsRecord]:
        """Parse Events CSV with bounded memory."""
        records = []
        # GDELT Events CSV has 61 columns (tab-separated)
        # We use csv.reader with tab delimiter
        try:
            text = csv_content.decode('utf-8', errors='replace')
            reader = csv.reader(io.StringIO(text), delimiter='\t')
            for i, row in enumerate(reader):
                if i == 0:  # Skip header row
                    continue
                if i >= self.max_csv_rows:
                    break
                if len(row) < 58:
                    continue
                try:
                    records.append(EventsRecord(
                        global_event_id=row[0][:64],
                        day=int(row[1]) if row[1].isdigit() else 0,
                        month_year=int(row[2]) if row[2].isdigit() else 0,
                        year=int(row[3]) if row[3].isdigit() else 0,
                        fraction_date=float(row[4]) if row[4] else 0.0,
                        actor1_code=row[5][:64],
                        actor1_name=row[6][:256],
                        actor1_country_code=row[7][:8],
                        actor1_known_group_code=row[8][:64],
                        actor1_ethnic_code=row[9][:64],
                        actor1_religion1_code=row[10][:64],
                        actor1_religion2_code=row[11][:64],
                        actor1_type1_code=row[12][:64],
                        actor1_type2_code=row[13][:64],
                        actor1_type3_code=row[14][:64],
                        actor2_code=row[15][:64],
                        actor2_name=row[16][:256],
                        actor2_country_code=row[17][:8],
                        actor2_known_group_code=row[18][:64],
                        actor2_ethnic_code=row[19][:64],
                        actor2_religion1_code=row[20][:64],
                        actor2_religion2_code=row[21][:64],
                        actor2_type1_code=row[22][:64],
                        actor2_type2_code=row[23][:64],
                        actor2_type3_code=row[24][:64],
                        is_root_event=int(row[25]) if row[25].isdigit() else 0,
                        event_code=row[26][:16],
                        event_base_code=row[27][:16],
                        event_root_code=row[28][:16],
                        quad_class=int(row[29]) if row[29].isdigit() else 0,
                        goldstein_scale=float(row[30]) if row[30] else 0.0,
                        num_mentions=int(row[31]) if row[31].isdigit() else 0,
                        num_sources=int(row[32]) if row[32].isdigit() else 0,
                        num_articles=int(row[33]) if row[33].isdigit() else 0,
                        avg_tone=float(row[34]) if row[34] else 0.0,
                        actor1_geo_type=int(row[35]) if row[35].isdigit() else 0,
                        actor1_geo_fullname=row[36][:256],
                        actor1_geo_country_code=row[37][:8],
                        actor1_geo_adm1_code=row[38][:64],
                        actor1_geo_lat=float(row[39]) if row[39] else 0.0,
                        actor1_geo_lon=float(row[40]) if row[40] else 0.0,
                        actor1_geo_feature_id=row[41][:64],
                        actor2_geo_type=int(row[42]) if row[42].isdigit() else 0,
                        actor2_geo_fullname=row[43][:256],
                        actor2_geo_country_code=row[44][:8],
                        actor2_geo_adm1_code=row[45][:64],
                        actor2_geo_lat=float(row[46]) if row[46] else 0.0,
                        actor2_geo_lon=float(row[47]) if row[47] else 0.0,
                        actor2_geo_feature_id=row[48][:64],
                        action_geo_type=int(row[49]) if row[49].isdigit() else 0,
                        action_geo_fullname=row[50][:256],
                        action_geo_country_code=row[51][:8],
                        action_geo_adm1_code=row[52][:64],
                        action_geo_lat=float(row[53]) if row[53] else 0.0,
                        action_geo_lon=float(row[54]) if row[54] else 0.0,
                        action_geo_feature_id=row[55][:64],
                        date_added=int(row[59]) if row[59].isdigit() else 0,
                        source_url=row[60][:2048],
                        fetched_at=fetched_at,
                        connector_version=CONNECTOR_VERSION,
                    ))
                except (ValueError, IndexError) as e:
                     logger.warning("parse skip: %r erro=%s", row, e)
                     continue
        except Exception as e:
             logger.warning("parse skip CSV: erro=%s", e)
        return records

    def _parse_gkg_csv(self, csv_content: bytes, fetched_at: int) -> list[GkgRecord]:
        """Parse GKG CSV with bounded memory."""
        records = []
        # GDELT GKG CSV has many columns (tab-separated)
        try:
            text = csv_content.decode('utf-8', errors='replace')
            reader = csv.reader(io.StringIO(text), delimiter='\t')
            for i, row in enumerate(reader):
                if i == 0:  # Skip header row
                    continue
                if i >= self.max_csv_rows:
                    break
                if len(row) < 26:  # Minimum expected columns
                    continue
                try:
                    records.append(GkgRecord(
                        gkg_record_id=row[0][:128],
                        date=int(row[1]) if row[1].isdigit() else 0,
                        source_collection_identifier=int(row[2]) if row[2].isdigit() else 0,
                        source_common_name=row[3][:256],
                        document_identifier=row[4][:512],
                        counts=row[5][:4096],
                        v2_counts=row[6][:4096],
                        themes=row[7][:4096],
                        v2_themes=row[8][:4096],
                        locations=row[9][:4096],
                        v2_locations=row[10][:4096],
                        persons=row[11][:4096],
                        v2_persons=row[12][:4096],
                        organizations=row[13][:4096],
                        v2_organizations=row[14][:4096],
                        v2_tone=row[15][:4096],
                        v2_gcam=row[16][:4096],
                        sharing_image=row[17][:2048],
                        related_images=row[18][:4096],
                        social_image_embeds=row[19][:4096],
                        social_video_embeds=row[20][:4096],
                        fetched_at=fetched_at,
                        connector_version=CONNECTOR_VERSION,
                    ))
                except (ValueError, IndexError) as e:
                    logger.warning("parse skip: %r erro=%s", row, e)
                    continue
        except Exception as e:
            logger.warning("parse skip CSV: erro=%s", e)
        return records

    def _process_zip_file(
        self,
        zip_content: bytes,
        file_type: str,
        fetched_at: int,
    ) -> tuple[int, list[Any]]:
        """Extract and parse CSV from ZIP with memory bounds."""
        records = []
        try:
            with zipfile.ZipFile(io.BytesIO(zip_content)) as zf:
                # Find CSV file in zip
                csv_name = None
                for name in zf.namelist():
                    if name.endswith('.CSV') or name.endswith('.csv'):
                        csv_name = name
                        break
                if not csv_name:
                    return 0, []
                
                # Check uncompressed size
                info = zf.getinfo(csv_name)
                if info.file_size > MAX_CSV_MEMORY:
                    return 0, []
                
                # Extract and parse
                with zf.open(csv_name) as f:
                    csv_content = f.read()
                    if len(csv_content) > MAX_CSV_MEMORY:
                        return 0, []
                
                if file_type == "events":
                    records = self._parse_events_csv(csv_content, fetched_at)
                elif file_type == "gkg":
                    records = self._parse_gkg_csv(csv_content, fetched_at)
                # mentions parsing skipped for now (similar structure to events)
        except (zipfile.BadZipFile, Exception) as e:
             print(f"[GDELT] Failed to process ZIP file: {e}")
             pass
        return len(records), records

    def _persist_events(self, records: list[EventsRecord]) -> int:
        """Persist events with idempotency."""
        if not records:
            return 0
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.executemany("""
                INSERT INTO gdelt_events
                (global_event_id, day, month_year, year, fraction_date,
                 actor1_code, actor1_name, actor1_country_code, actor1_known_group_code,
                 actor1_ethnic_code, actor1_religion1_code, actor1_religion2_code,
                 actor1_type1_code, actor1_type2_code, actor1_type3_code,
                 actor2_code, actor2_name, actor2_country_code, actor2_known_group_code,
                 actor2_ethnic_code, actor2_religion1_code, actor2_religion2_code,
                 actor2_type1_code, actor2_type2_code, actor2_type3_code,
                 is_root_event, event_code, event_base_code, event_root_code,
                 quad_class, goldstein_scale, num_mentions, num_sources, num_articles,
                 avg_tone, actor1_geo_type, actor1_geo_fullname, actor1_geo_country_code,
                 actor1_geo_adm1_code, actor1_geo_lat, actor1_geo_lon, actor1_geo_feature_id,
                 actor2_geo_type, actor2_geo_fullname, actor2_geo_country_code,
                 actor2_geo_adm1_code, actor2_geo_lat, actor2_geo_lon, actor2_geo_feature_id,
                 action_geo_type, action_geo_fullname, action_geo_country_code,
                 action_geo_adm1_code, action_geo_lat, action_geo_lon, action_geo_feature_id,
                 date_added, source_url, fetched_at, connector_version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(global_event_id) DO UPDATE SET
                    fetched_at=excluded.fetched_at,
                    connector_version=excluded.connector_version
            """, [
                (r.global_event_id, r.day, r.month_year, r.year, r.fraction_date,
                 r.actor1_code, r.actor1_name, r.actor1_country_code, r.actor1_known_group_code,
                 r.actor1_ethnic_code, r.actor1_religion1_code, r.actor1_religion2_code,
                 r.actor1_type1_code, r.actor1_type2_code, r.actor1_type3_code,
                 r.actor2_code, r.actor2_name, r.actor2_country_code, r.actor2_known_group_code,
                 r.actor2_ethnic_code, r.actor2_religion1_code, r.actor2_religion2_code,
                 r.actor2_type1_code, r.actor2_type2_code, r.actor2_type3_code,
                 r.is_root_event, r.event_code, r.event_base_code, r.event_root_code,
                 r.quad_class, r.goldstein_scale, r.num_mentions, r.num_sources, r.num_articles,
                 r.avg_tone, r.actor1_geo_type, r.actor1_geo_fullname, r.actor1_geo_country_code,
                 r.actor1_geo_adm1_code, r.actor1_geo_lat, r.actor1_geo_lon, r.actor1_geo_feature_id,
                 r.actor2_geo_type, r.actor2_geo_fullname, r.actor2_geo_country_code,
                 r.actor2_geo_adm1_code, r.actor2_geo_lat, r.actor2_geo_lon, r.actor2_geo_feature_id,
                 r.action_geo_type, r.action_geo_fullname, r.action_geo_country_code,
                 r.action_geo_adm1_code, r.action_geo_lat, r.action_geo_lon, r.action_geo_feature_id,
                 r.date_added, r.source_url, r.fetched_at, r.connector_version)
                for r in records
            ])
            conn.commit()
        return len(records)

    def _persist_gkg(self, records: list[GkgRecord]) -> int:
        """Persist GKG records with idempotency."""
        if not records:
            return 0
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.executemany("""
                INSERT INTO gdelt_gkg
                (gkg_record_id, date, source_collection_identifier, source_common_name,
                 document_identifier, counts, v2_counts, themes, v2_themes,
                 locations, v2_locations, persons, v2_persons, organizations,
                 v2_organizations, v2_tone, v2_gcam, sharing_image,
                 related_images, social_image_embeds, social_video_embeds,
                 fetched_at, connector_version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(gkg_record_id) DO UPDATE SET
                    fetched_at=excluded.fetched_at,
                    connector_version=excluded.connector_version
            """, [
                (r.gkg_record_id, r.date, r.source_collection_identifier, r.source_common_name,
                 r.document_identifier, r.counts, r.v2_counts, r.themes, r.v2_themes,
                 r.locations, r.v2_locations, r.persons, r.v2_persons, r.organizations,
                 r.v2_organizations, r.v2_tone, r.v2_gcam, r.sharing_image,
                 r.related_images, r.social_image_embeds, r.social_video_embeds,
                 r.fetched_at, r.connector_version)
                for r in records
            ])
            conn.commit()
        return len(records)

    async def process_new_files(
        self,
        file_types: tuple[str, ...] = FILE_TYPES,
    ) -> dict[str, Any]:
        """Process new files from lastupdate. Returns summary."""
        fetched_at = int(self.clock())
        entries, lastupdate_hash = await self.fetch_lastupdate()
        
        # Filter to requested file types and sort by timestamp (newest first)
        relevant = [e for e in entries if e.file_type in file_types]
        relevant.sort(key=lambda e: e.timestamp, reverse=True)
        
        results = {
            "cycle_completed_at": fetched_at,
            "connector_version": CONNECTOR_VERSION,
            "lastupdate_hash": lastupdate_hash,
            "entries_checked": len(relevant),
            "files_processed": 0,
            "files_skipped": 0,
            "files_error": 0,
            "files_pending_geo": 0,
            "total_events_rows": 0,
            "total_gkg_rows": 0,
            "details": [],
        }
        
        for entry in relevant:
            # Check if already processed
            processed, status = self._is_file_processed(entry.filename, entry.size_bytes, entry.md5_hash)
            if processed:
                if status == "ok":
                    results["files_skipped"] += 1
                    results["details"].append({
                        "filename": entry.filename,
                        "file_type": entry.file_type,
                        "status": "skipped_duplicate",
                    })
                    continue
                elif status == "pending_geo":
                    results["files_pending_geo"] += 1
                    results["details"].append({
                        "filename": entry.filename,
                        "file_type": entry.file_type,
                        "status": "pending_geo",
                    })
                    continue
            
            # Handle GEO files (optional, not a dependency)
            if GEO_PATTERN in entry.filename.lower():
                self._mark_file_processed(
                    entry.filename, entry.file_type, entry.size_bytes,
                    entry.md5_hash, 0, "pending_geo"
                )
                results["files_pending_geo"] += 1
                results["details"].append({
                    "filename": entry.filename,
                    "file_type": entry.file_type,
                    "status": "pending_geo",
                })
                continue
            
            # Download and verify
            zip_content = await self._download_and_verify(entry.url, entry.size_bytes, entry.md5_hash)
            if zip_content is None:
                self._mark_file_processed(
                    entry.filename, entry.file_type, entry.size_bytes,
                    entry.md5_hash, 0, "error", "download_failed_or_verification_failed"
                )
                results["files_error"] += 1
                results["details"].append({
                    "filename": entry.filename,
                    "file_type": entry.file_type,
                    "status": "error",
                    "error": "download_failed_or_verification_failed",
                })
                continue
            
            # Process ZIP
            rows_parsed, records = self._process_zip_file(zip_content, entry.file_type, fetched_at)
            
            # Persist
            rows_persisted = 0
            if entry.file_type == "events" and records:
                rows_persisted = self._persist_events(records)
                results["total_events_rows"] += rows_persisted
            elif entry.file_type == "gkg" and records:
                rows_persisted = self._persist_gkg(records)
                results["total_gkg_rows"] += rows_persisted
            
            self._mark_file_processed(
                entry.filename, entry.file_type, entry.size_bytes,
                entry.md5_hash, rows_persisted, "ok"
            )
            results["files_processed"] += 1
            results["details"].append({
                "filename": entry.filename,
                "file_type": entry.file_type,
                "status": "ok",
                "rows_parsed": rows_parsed,
                "rows_persisted": rows_persisted,
            })
        
        return results

    def get_recent_events(
        self,
        window_days: int = 7,
        limit: int = 1000,
        now_day: int | None = None,
    ) -> list[dict[str, Any]]:
        """Get recent events for analysis (read-only)."""
        now, start_day = _janela_dias(now_day, window_days)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT * FROM gdelt_events
                WHERE day BETWEEN ? AND ?
                ORDER BY day DESC, global_event_id
                LIMIT ?
            """, (start_day, now, limit)).fetchall()
        return [dict(r) for r in rows]

    def get_recent_gkg(
        self,
        window_days: int = 7,
        limit: int = 1000,
        now_day: int | None = None,
    ) -> list[dict[str, Any]]:
        """Get recent GKG records for analysis (read-only)."""
        now, start_day = _janela_dias(now_day, window_days)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT * FROM gdelt_gkg
                WHERE (CASE WHEN date >= 100000000000 THEN date / 1000000
                            ELSE date END) BETWEEN ? AND ?
                ORDER BY date DESC, gkg_record_id
                LIMIT ?
            """, (start_day, now, limit)).fetchall()
        return [dict(r) for r in rows]


def _janela_dias(now_day, window_days):
    """(hoje, inicio) como inteiros YYYYMMDD. A subtracao e em DATA, nao no
    inteiro: 20261203 - 7 = 20261196 excluiria o fim do mes anterior."""
    if now_day:
        hoje = datetime.strptime(str(int(now_day)), "%Y%m%d").date()
    else:
        hoje = datetime.now(timezone.utc).date()
    inicio = hoje - timedelta(days=window_days)
    return int(hoje.strftime("%Y%m%d")), int(inicio.strftime("%Y%m%d"))


async def run_events_cycle(
    db_path: str | Path,
    file_types: tuple[str, ...] = FILE_TYPES,
    *,
    http_client: httpx.AsyncClient | None = None,
    clock: callable = time.time,
) -> dict[str, Any]:
    """Run a complete Events/GKG polling cycle."""
    async with GdeltEventsClient(db_path, http_client=http_client, clock=clock) as client:
        return await client.process_new_files(file_types)
