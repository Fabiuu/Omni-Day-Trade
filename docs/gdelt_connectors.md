# GDELT Connectors for Omni Day Trade

Two independent connectors for GDELT data, used as **context only** (never as trade triggers <5min).

## 1. GDELT DOC 2.0 API Client (`engine.data.gdelt_doc`)

**Source:** https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/  
**Endpoint:** `https://api.gdeltproject.org/api/v2/doc/doc`  
**Authentication:** None (public API)  
**License:** GDELT datasets unrestricted for free analysis; index metadata only, no third-party article bodies

### Quotas & Rate Limits (self-enforced)
| Limit | Value |
|-------|-------|
| Requests per second | 1 req / 5s (min 6s between queries) |
| Max records per query | 250 |
| Response size limit | 2 MB |
| Polling cadence | 15–20 minutes |
| Context window | 6 hours (default) |

### Usage
```python
from engine.data.gdelt_doc import GdeltDocClient, run_doc_cycle

# Single query
async with GdeltDocClient("gdelt_doc.sqlite") as client:
    result = await client.query("(forex OR central bank OR interest rate)")
    articles = client.get_recent_articles(window_s=6*3600, limit=50)

# Full polling cycle (multiple queries spaced >=6s)
summary = await run_doc_cycle("gdelt_doc.sqlite", queries=[
    "(forex OR currency)",
    "(central bank OR interest rate OR inflation)",
    "(GDP OR employment OR CPI)",
])
```

### Output Schema (SQLite)
- `gdelt_doc_articles`: url (PK), title, domain, language, published_epoch, fetched_at, connector_version, content_digest, raw_response_hash, query_used
- `gdelt_doc_queries`: query, fetched_at, connector_version, status, articles_count, raw_response_hash, error_message

### Validation Rules
- HTTP 200 with error payload → `status="error_in_200"` (never treated as success)
- Invalid JSON → `status="parse_error"`
- Duplicate URLs → deduplicated (first wins)
- Invalid articles (bad URL, empty title, future date) → filtered out

---

## 2. GDELT Events/GKG via lastupdate (`engine.data.gdelt_events`)

**Source:** https://data.gdeltproject.org/gdeltv2/lastupdate.txt  
**Base URL:** https://data.gdeltproject.org/gdeltv2/  
**Authentication:** None (public)  
**License:** Same as above

### File Types Processed
| Type | Table | Description |
|------|-------|-------------|
| `events` | `gdelt_events` | GDELT Event Database (CAMEO coded) |
| `gkg` | `gdelt_gkg` | Global Knowledge Graph |
| `mentions` | — | Skipped (not implemented) |
| `geo` | — | Marked `pending_geo`, not a dependency |

### Quotas & Limits (self-enforced)
| Limit | Value |
|-------|-------|
| Polling cadence | 15 minutes |
| Max ZIP download | 100 MB |
| Max CSV rows parsed | 500,000 per file |
| Max CSV memory | 50 MB |
| Streaming chunk size | 64 KB |

### Usage
```python
from engine.data.gdelt_events import GdeltEventsClient, run_events_cycle

# Full cycle (fetches lastupdate, downloads new files, parses, persists)
async with GdeltEventsClient("gdelt_events.sqlite") as client:
    summary = await client.process_new_files()

# Or one-shot
summary = await run_events_cycle("gdelt_events.sqlite")

# Query recent data for analysis
events = client.get_recent_events(window_days=7, limit=1000)
gkg = client.get_recent_gkg(window_days=7, limit=1000)
```

### Output Schema (SQLite)
- `gdelt_events`: 61 columns matching GDELT Events schema + fetched_at, connector_version (PK: global_event_id)
- `gdelt_gkg`: 21 columns matching GKG schema + fetched_at, connector_version (PK: gkg_record_id)
- `gdelt_files_processed`: filename (PK), file_type, size_bytes, md5_hash, rows_processed, status, fetched_at, connector_version, error_message
- `gdelt_lastupdate_log`: fetched_at, connector_version, raw_content_hash, entries_found, status

### Validation Rules
- Size/hash verified before parsing (Content-Length + MD5 from lastupdate)
- ZIP bounded extraction (max 50MB uncompressed)
- Truncated/corrupt ZIP → 0 rows, marked error
- Duplicate files (same name+size+hash) → skipped
- GEO unavailability → `pending_geo`, never blocks cycle

---

## Common Properties

| Property | Value |
|----------|-------|
| Connector version | `1.0.0` |
| User-Agent | `OmniDayT/1.0 GDELT-<type> personal research (15-min cadence)` |
| Temp/cache location | `/tmp` (never in repo) |
| Secrets in code/logs | **Never** |
| Real money trading | **Prohibited** (DEMO only) |
| Article bodies stored | **Never** (metadata/digests only) |

---

## Testing

Run all GDELT connector tests:
```bash
.venv/bin/pytest tests/test_gdelt_doc.py tests/test_gdelt_events.py -v
```

Fixtures cover:
- HTTP 200 with error payload
- Malformed/truncated JSON
- ZIP truncated/corrupt
- Duplicate deduplication
- Size/hash verification
- Backoff/Retry-After simulation
- Idempotent persistence
- Provenance tracking

---

## Integration Notes

- **Context only**: These connectors provide news/macro context for AI agents. Never used for entry timing <5min.
- **No third-party content**: Only GDELT index metadata (titles, URLs, dates, codes) stored. Article bodies never fetched/stored per GDELT license.
- **Idempotency**: All writes use `ON CONFLICT DO UPDATE` on primary keys (URL for DOC, global_event_id/gkg_record_id for Events/GKG).
- **Provenance**: Every record carries `fetched_at`, `connector_version`, source URL/ID, and raw response hash.
- **Backoff**: Rate limiting enforced client-side; server 429/5xx logged but not auto-retried (operator decides).
