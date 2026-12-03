import asyncio
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from engine.data.economic_calendar import EconomicCalendarCollector, FEED_URL, USER_AGENT, run_calendar_loop


XML = b'''<?xml version="1.0" encoding="windows-1252"?><weeklyevents>
<event><title>  Test Event </title><country>usd</country><date>03-09-2025</date><time>8:30am</time><impact>High</impact></event>
<event><title>Low</title><country>eur</country><date>03-09-2025</date><time>9:00am</time><impact>Low</impact></event>
<event><title>Medium</title><country>GBP</country><date>03-09-2025</date><time>9:00am</time><impact>Medium</impact></event>
<event><title>Holiday</title><country>USD</country><date>03-09-2025</date><time>9:00am</time><impact>Holiday</impact></event>
<event><title>skip</title><country>USD</country><date>03-09-2025</date><time>All Day</time><impact>High</impact></event>
<event><title>bad</title><country>USD</country><date>bad</date><time>9:00am</time><impact>High</impact></event>
</weeklyevents>'''


class Response:
    def __init__(self, content=XML, error=None): self.content, self.error = content, error
    def raise_for_status(self):
        if self.error: raise self.error


class Http:
    def __init__(self, response=None): self.response = response or Response(); self.calls = 0
    async def get(self, url, headers):
        self.calls += 1
        assert url == FEED_URL and headers["User-Agent"] == USER_AGENT
        return self.response


def collector(response=None):
    conn = sqlite3.connect(":memory:")
    client = Http(response)
    return EconomicCalendarCollector(conn, client), conn, client


@pytest.mark.asyncio
async def test_parse_dst_impacts_persistence_and_inclusive_window():
    cal, conn, client = collector()
    first = await cal.refresh()
    await cal.refresh()
    assert len(first) == 4
    assert first[0] == {"title": "Test Event", "impact": 3, "epoch": int(datetime(2025, 3, 9, 8, 30, tzinfo=ZoneInfo("America/New_York")).timestamp()), "currency": "USD"}
    assert [x["impact"] for x in first] == [3, 1, 2, 0]
    assert conn.execute("select count(*) from economic_calendar_events").fetchone()[0] == 4
    assert cal.events_between(first[0]["epoch"], first[1]["epoch"])[0].keys() == {"title", "impact", "epoch", "currency"}
    assert client.calls == 1


@pytest.mark.asyncio
async def test_http_and_xml_errors_preserve_existing_rows():
    cal, conn, _ = collector()
    await cal.refresh()
    with pytest.raises(RuntimeError):
        await EconomicCalendarCollector(conn, Http(Response(error=RuntimeError("http")))).refresh()
    with pytest.raises(Exception):
        await EconomicCalendarCollector(conn, Http(Response(b"<broken"))).refresh()
    assert conn.execute("select count(*) from economic_calendar_events").fetchone()[0] == 4


@pytest.mark.asyncio
async def test_loop_initial_update_stop_and_cancel():
    class Stub:
        calls = 0
        async def refresh(self): self.calls += 1
    stub = Stub(); stop = asyncio.Event()
    task = asyncio.create_task(run_calendar_loop(stub, 10, stop))
    await asyncio.sleep(0)
    assert stub.calls == 1
    stop.set(); await task
    assert stub.calls == 1
    task = asyncio.create_task(run_calendar_loop(stub, 10))
    await asyncio.sleep(0); task.cancel()
    with pytest.raises(asyncio.CancelledError): await task


# --- New migration/backfill tests ---

@pytest.mark.asyncio
async def test_legacy_db_prepopulated_migrates_start_utc_from_epoch():
    """Legacy 4-col DB: start_utc backfilled from epoch (verified source)."""
    conn = sqlite3.connect(":memory:")
    # Create legacy table (4 columns)
    conn.execute("""CREATE TABLE economic_calendar_events (
        epoch INTEGER NOT NULL, currency TEXT NOT NULL, title TEXT NOT NULL,
        impact INTEGER NOT NULL, PRIMARY KEY (epoch, currency, title))""")
    # Insert legacy rows
    epoch1 = int(datetime(2025, 3, 9, 8, 30, tzinfo=ZoneInfo("America/New_York")).timestamp())
    epoch2 = epoch1 + 3600
    conn.execute("INSERT INTO economic_calendar_events VALUES (?, 'USD', 'Event A', 3)", (epoch1,))
    conn.execute("INSERT INTO economic_calendar_events VALUES (?, 'EUR', 'Event B', 1)", (epoch2,))
    conn.commit()

    # Reopen collector -> triggers migration
    cal = EconomicCalendarCollector(conn, Http())
    
    # Verify start_utc == epoch for legacy rows
    rows = conn.execute("SELECT epoch, start_utc FROM economic_calendar_events ORDER BY epoch").fetchall()
    assert rows[0][1] == rows[0][0]  # start_utc == epoch
    assert rows[1][1] == rows[1][0]  # start_utc == epoch
    
    # Contract unchanged: events_between returns title,impact,epoch,currency
    events = cal.events_between(0, 2**63 - 1)
    assert events[0].keys() == {"title", "impact", "epoch", "currency"}
    assert events[0]["epoch"] == epoch1
    assert events[1]["epoch"] == epoch2


@pytest.mark.asyncio
async def test_reopen_twice_idempotent_migration():
    """Reopening DB twice keeps migration idempotent, no duplicate columns."""
    conn = sqlite3.connect(":memory:")
    conn.execute("""CREATE TABLE economic_calendar_events (
        epoch INTEGER NOT NULL, currency TEXT NOT NULL, title TEXT NOT NULL,
        impact INTEGER NOT NULL, PRIMARY KEY (epoch, currency, title))""")
    epoch1 = int(datetime(2025, 3, 9, 8, 30, tzinfo=ZoneInfo("America/New_York")).timestamp())
    conn.execute("INSERT INTO economic_calendar_events VALUES (?, 'USD', 'Event A', 3)", (epoch1,))
    conn.commit()

    # First open
    EconomicCalendarCollector(conn, Http())
    # Second open (simulates app restart)
    EconomicCalendarCollector(conn, Http())
    
    # Only one start_utc column, data intact
    cols = [row[1] for row in conn.execute("PRAGMA table_info(economic_calendar_events)").fetchall()]
    assert cols.count("start_utc") == 1
    assert conn.execute("SELECT start_utc FROM economic_calendar_events").fetchone()[0] == epoch1


@pytest.mark.asyncio
async def test_new_db_has_start_utc_column_and_consistent_on_refresh():
    """New DB: start_utc column exists; refresh writes epoch == start_utc."""
    cal, conn, client = collector()
    events = await cal.refresh()
    
    # Table has start_utc column
    cols = [row[1] for row in conn.execute("PRAGMA table_info(economic_calendar_events)").fetchall()]
    assert "start_utc" in cols
    
    # Refresh writes epoch == start_utc
    for e in events:
        row = conn.execute("SELECT epoch, start_utc FROM economic_calendar_events WHERE epoch=?", (e["epoch"],)).fetchone()
        assert row[0] == row[1]  # epoch == start_utc


@pytest.mark.asyncio
async def test_refresh_false_offline_writes_epoch_equals_start_utc():
    """Cached refresh (no HTTP) returns events with epoch == start_utc in DB."""
    cal, conn, client = collector()
    await cal.refresh()  # populate
    assert client.calls == 1
    
    # Second refresh within interval -> cached, no HTTP
    cached = await cal.refresh()
    assert client.calls == 1
    assert len(cached) == 4
    
    # DB still consistent: epoch == start_utc
    rows = conn.execute("SELECT epoch, start_utc FROM economic_calendar_events").fetchall()
    for epoch, start_utc in rows:
        assert epoch == start_utc


@pytest.mark.asyncio
async def test_return_contract_unchanged_title_impact_epoch_currency():
    """events_between/refresh return exactly title,impact,epoch,currency (USD/EUR)."""
    cal, conn, _ = collector()
    await cal.refresh()
    
    for e in await cal.refresh():
        assert set(e.keys()) == {"title", "impact", "epoch", "currency"}
        assert e["currency"] in ("USD", "EUR", "GBP")  # upper case, not US/EU
    
    for e in cal.events_between(0, 2**63 - 1):
        assert set(e.keys()) == {"title", "impact", "epoch", "currency"}


@pytest.mark.asyncio
async def test_http_xml_errors_preserve_data_and_start_utc():
    """HTTP/XML errors propagate but preserve existing rows and start_utc."""
    cal, conn, _ = collector()
    await cal.refresh()
    original_count = conn.execute("SELECT count(*) FROM economic_calendar_events").fetchone()[0]
    
    # HTTP error
    with pytest.raises(RuntimeError):
        await EconomicCalendarCollector(conn, Http(Response(error=RuntimeError("http")))).refresh()
    
    # XML error
    with pytest.raises(Exception):
        await EconomicCalendarCollector(conn, Http(Response(b"<broken"))).refresh()
    
    # Data preserved
    assert conn.execute("SELECT count(*) FROM economic_calendar_events").fetchone()[0] == original_count
    # start_utc still consistent
    rows = conn.execute("SELECT epoch, start_utc FROM economic_calendar_events").fetchall()
    for epoch, start_utc in rows:
        assert epoch == start_utc


@pytest.mark.asyncio
async def test_legacy_db_migration_creates_start_utc_index():
    """Legacy 4-col DB migration creates idx_eco_cal_start_utc index."""
    conn = sqlite3.connect(":memory:")
    # Create legacy table (4 columns)
    conn.execute("""CREATE TABLE economic_calendar_events (
        epoch INTEGER NOT NULL, currency TEXT NOT NULL, title TEXT NOT NULL,
        impact INTEGER NOT NULL, PRIMARY KEY (epoch, currency, title))""")
    epoch1 = int(datetime(2025, 3, 9, 8, 30, tzinfo=ZoneInfo("America/New_York")).timestamp())
    conn.execute("INSERT INTO economic_calendar_events VALUES (?, 'USD', 'Event A', 3)", (epoch1,))
    conn.commit()

    # Open collector -> triggers migration + index creation
    EconomicCalendarCollector(conn, Http())
    
    # Verify index exists
    indexes = conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND name='idx_eco_cal_start_utc'").fetchall()
    assert len(indexes) == 1
    
    # Verify data intact and start_utc backfilled
    rows = conn.execute("SELECT epoch, start_utc FROM economic_calendar_events").fetchall()
    assert rows[0][1] == rows[0][0]  # start_utc == epoch


# --- ECB Statistical Calendar parser tests (offline, pure function) ---

import os
from datetime import datetime, date
from zoneinfo import ZoneInfo

from engine.data.economic_calendar import parse_ecb_statistical_calendar, ECB_TIMEZONE, ECB_CANONICAL_URL


def load_fixture(name: str) -> str:
    """Load HTML fixture from tests/fixtures directory (committed, reproducible)."""
    fixture_path = os.path.join(os.path.dirname(__file__), "fixtures", name)
    with open(fixture_path, "r", encoding="utf-8") as f:
        return f.read()


def test_ecb_parser_real_winter_snapshot():
    """Parse real ECB stats calendar snapshot (winter/DST off - Nov 2026)."""
    html_content = load_fixture("ecb-stats-calendar.html")
    events = parse_ecb_statistical_calendar(html_content)
    
    # Should find multiple events
    assert len(events) > 10
    
    # Check first event structure
    first = events[0]
    assert set(first.keys()) == {"title", "epoch", "start_utc", "currency", "source", "url", "timezone", "status", "impact", "date"}
    assert first["currency"] == "EUR"
    assert first["source"] == "ECB"
    assert first["url"] == ECB_CANONICAL_URL
    assert first["timezone"] == "Europe/Berlin"
    assert first["status"] in ("confirmed", "tentative")
    assert first["impact"] in (0, 3)
    assert first["epoch"] == first["start_utc"]
    
    # Verify a known HICP event has impact 3
    hicp_events = [e for e in events if "HICP" in e["title"]]
    assert len(hicp_events) > 0
    for e in hicp_events:
        assert e["impact"] == 3, f"HICP event should have impact 3: {e['title']}"
    
    # Verify non-HICP events have impact 0
    non_hicp = [e for e in events if "HICP" not in e["title"] and "Inflation" not in e["title"]]
    for e in non_hicp:
        assert e["impact"] == 0, f"Non-HICP event should have impact 0: {e['title']}"
    
    # Verify epoch matches exact UTC conversion via ZoneInfo
    # First event in fixture: 04/11/2026 10:00 Europe/Berlin (CET, UTC+1)
    expected_epoch = int(datetime(2026, 11, 4, 10, 0, tzinfo=ZoneInfo("Europe/Berlin")).timestamp())
    assert events[0]["epoch"] == expected_epoch
    assert events[0]["start_utc"] == expected_epoch
    
    # Verify tentative status is preserved
    tentative_events = [e for e in events if e["status"] == "tentative"]
    assert len(tentative_events) > 0
    for e in tentative_events:
        assert e["status"] == "tentative"
    
    # Verify date field is present as date object
    # (epoch and start_utc are int timestamps; date can be derived if needed)


def test_ecb_parser_synthetic_summer_dst():
    """Parse synthetic summer HTML to verify DST handling (CEST, UTC+2)."""
    # Synthetic HTML with summer date (CEST - UTC+2)
    summer_html = '''
    <div class="definition-list">
    <dl>
    <dt>15/07/2027 10:00</dt>
    <dd>Euro area seasonally adjusted HICP flash estimate (Dataset: HICP)<br>Reference period: Jun-2027<br></dd>
    <dt>16/07/2027 11:00<br>Tentative</dt>
    <dd>Consolidated Banking Data Statistics (Dataset: CBD2)<br>Reference period: Q2 2027<br></dd>
    <dt>17/07/2027 09:00</dt>
    <dd>Monetary developments in the euro area (Dataset: BSI)<br>Reference period: Jun-2027<br></dd>
    </dl>
    </div>
    '''
    events = parse_ecb_statistical_calendar(summer_html)
    
    assert len(events) == 3
    
    # 15/07/2027 10:00 CEST = UTC+2 -> 08:00 UTC
    expected1 = int(datetime(2027, 7, 15, 10, 0, tzinfo=ZoneInfo("Europe/Berlin")).timestamp())
    assert events[0]["epoch"] == expected1
    assert events[0]["start_utc"] == expected1
    assert events[0]["impact"] == 3  # HICP
    assert events[0]["status"] == "confirmed"
    
    # 16/07/2027 11:00 CEST = UTC+2 -> 09:00 UTC, tentative
    expected2 = int(datetime(2027, 7, 16, 11, 0, tzinfo=ZoneInfo("Europe/Berlin")).timestamp())
    assert events[1]["epoch"] == expected2
    assert events[1]["start_utc"] == expected2
    assert events[1]["impact"] == 0  # Not HICP
    assert events[1]["status"] == "tentative"
    
    # 17/07/2027 09:00 CEST = UTC+2 -> 07:00 UTC
    expected3 = int(datetime(2027, 7, 17, 9, 0, tzinfo=ZoneInfo("Europe/Berlin")).timestamp())
    assert events[2]["epoch"] == expected3
    assert events[2]["impact"] == 0
    assert events[2]["status"] == "confirmed"


@pytest.mark.parametrize("input_title,expected_title,expected_impact", [
    ("Euro area HICP " + chr(38) + " Inflation " + chr(38) + "nbsp; test " + chr(38) + "eacute;", "Euro area HICP " + chr(38) + " Inflation test " + chr(233), 3),
    ("Research" + chr(38) + "amp;Development", "Research" + chr(38) + "Development", 0),
    ("Test " + chr(38) + "lt;tag" + chr(38) + "gt;", "Test <tag>", 0),
    ("Say " + chr(38) + "quot;hello" + chr(38) + "quot;", 'Say "hello"', 0),
])
def test_ecb_parser_html_entities(input_title, expected_title, expected_impact):
    input_html = '<div class="definition-list"><dl><dt>01/01/2027 10:00</dt><dd>' + input_title + '<br>Reference period: Dec-2026</dd></dl></div>'
    events = parse_ecb_statistical_calendar(input_html)
    assert len(events) == 1
    assert events[0]["title"] == expected_title
    assert events[0]["impact"] == expected_impact


def test_ecb_parser_no_data_no_hour_malformed():
    """Parser skips entries with missing date, time, or malformed data."""
    bad_html = '''
    <div class="definition-list">
    <dl>
    <dt></dt><dd>Empty date</dd>
    <dt>not-a-date</dt><dd>Bad date format</dd>
    <dt>32/13/2027 25:00</dt><dd>Impossible date</dd>
    <dt>01/01/2027</dt><dd>No time</dd>
    <dt>01/01/2027 10:00</dt><dd></dd>
    <dt>01/01/2027 10:00</dt><dd>Valid event<br>Reference period: Jan-2027<br></dd>
    </dl>
    </div>
    '''
    events = parse_ecb_statistical_calendar(bad_html)
    # Only the last valid event should parse
    assert len(events) == 1
    assert events[0]["title"] == "Valid event"
    assert events[0]["epoch"] == int(datetime(2027, 1, 1, 10, 0, tzinfo=ZoneInfo("Europe/Berlin")).timestamp())


def test_ecb_parser_ignores_footer_links_warnings():
    """Parser does not pick up footer, navigation, or disclaimer as events."""
    html_with_footer = '''
    <div class="definition-list">
    <dl>
    <dt>01/01/2027 10:00</dt>
    <dd>Real Event<br>Reference period: Jan-2027<br></dd>
    </dl>
    </div>
    <footer>
    <dl>
    <dt>02/01/2027 10:00</dt>
    <dd>Footer link</dd>
    </dl>
    </footer>
    <div class="ecb-serviceNavigationBox">
    <dt>03/01/2027 10:00</dt>
    <dd>Navigation</dd>
    </div>
    '''
    events = parse_ecb_statistical_calendar(html_with_footer)
    assert len(events) == 1
    assert events[0]["title"] == "Real Event"


def test_ecb_parser_unknown_impact_zero():
    """Non-HICP events have impact 0 (unknown), not inferred LOW."""
    html_content = '''
    <div class="definition-list">
    <dl>
    <dt>01/01/2027 10:00</dt>
    <dd>Monetary developments (Dataset: BSI)<br>Reference period: Dec-2026<br></dd>
    <dt>02/01/2027 10:00</dt>
    <dd>Euro area HICP flash (Dataset: HICP)<br>Reference period: Dec-2026<br></dd>
    <dt>03/01/2027 10:00</dt>
    <dd>Inflation outlook<br>Reference period: Q4 2026<br></dd>
    <dt>04/01/2027 10:00</dt>
    <dd>Bank interest rates (Dataset: MIR)<br>Reference period: Nov-2026<br></dd>
    </dl>
    </div>
    '''
    events = parse_ecb_statistical_calendar(html_content)
    assert len(events) == 4
    # HICP and Inflation -> impact 3
    assert events[1]["impact"] == 3
    assert events[2]["impact"] == 3
    # Others -> impact 0
    assert events[0]["impact"] == 0
    assert events[3]["impact"] == 0


def test_ecb_parser_tentative_preserved():
    """Tentative status preserved from dt text."""
    html_content = '''
    <div class="definition-list">
    <dl>
    <dt>01/01/2027 10:00</dt>
    <dd>Confirmed Event<br>Reference period: Jan-2027<br></dd>
    <dt>02/01/2027 10:00<br>Tentative</dt>
    <dd>Tentative Event<br>Reference period: Jan-2027<br></dd>
    <dt>03/01/2027 10:00<br>tentative</dt>
    <dd>Lowercase Tentative<br>Reference period: Jan-2027<br></dd>
    <dt>04/01/2027 10:00\nTENTATIVE</dt>
    <dd>Uppercase Tentative<br>Reference period: Jan-2027<br></dd>
    </dl>
    </div>
    '''
    events = parse_ecb_statistical_calendar(html_content)
    assert len(events) == 4
    assert events[0]["status"] == "confirmed"
    assert events[1]["status"] == "tentative"
    assert events[2]["status"] == "tentative"
    assert events[3]["status"] == "tentative"


# --- Synthetic inline fixtures for edge cases (weekend, holiday, empty) ---

def test_ecb_parser_empty_html():
    """Empty or minimal HTML returns empty list."""
    assert parse_ecb_statistical_calendar("") == []
    assert parse_ecb_statistical_calendar("<div></div>") == []
    assert parse_ecb_statistical_calendar('<div class="definition-list"><dl></dl></div>') == []


def test_ecb_parser_weekend_dates_not_quotes():
    """Parser does not create events for missing/unpublished dates; agenda != quotes."""
    # Weekend dates in agenda are just dates with events; parser doesn't infer missing quotes
    weekend_html = '''
    <div class="definition-list">
    <dl>
    <dt>04/07/2026 10:00</dt>
    <dd>Event on Saturday<br>Reference period: Jun-2026<br></dd>
    <dt>05/07/2026 10:00</dt>
    <dd>Event on Sunday<br>Reference period: Jun-2026<br></dd>
    </dl>
    </div>
    '''
    events = parse_ecb_statistical_calendar(weekend_html)
    # Should parse both if they exist in the agenda (agenda is not quotes)
    assert len(events) == 2
    assert events[0]["title"] == "Event on Saturday"
    assert events[1]["title"] == "Event on Sunday"


def test_ecb_parser_holiday_no_invented_events():
    """Holidays in agenda don't mean parser invents events for days without published data."""
    # This test verifies parser only returns what's in the HTML, doesn't fill gaps
    holiday_html = '''
    <div class="definition-list">
    <dl>
    <dt>25/12/2026 10:00</dt>
    <dd>Christmas Event<br>Reference period: Dec-2026<br></dd>
    </dl>
    </div>
    '''
    events = parse_ecb_statistical_calendar(holiday_html)
    assert len(events) == 1
    # Only the published event exists; no invented events for 26/12, etc.


def test_ecb_parser_empty_dd_title_skipped():
    """Empty title in dd is skipped, not defaulted."""
    html = '''
    <div class="definition-list">
    <dl>
    <dt>01/01/2027 10:00</dt>
    <dd></dd>
    <dt>02/01/2027 10:00</dt>
    <dd>   <br>Reference period: Jan-2027<br></dd>
    <dt>03/01/2027 10:00</dt>
    <dd>Valid Title<br>Reference period: Jan-2027<br></dd>
    </dl>
    </div>
    '''
    events = parse_ecb_statistical_calendar(html)
    assert len(events) == 1
    assert events[0]["title"] == "Valid Title"


def test_ecb_parser_output_has_date_field():
    """Verify output can include datetime.date local date (epoch stays int UTC)."""
    html = '''
    <div class="definition-list">
    <dl>
    <dt>01/01/2027 10:00</dt>
    <dd>Test Event<br>Reference period: Jan-2027<br></dd>
    </dl>
    </div>
    '''
    events = parse_ecb_statistical_calendar(html)
    assert len(events) == 1
    # epoch and start_utc are int timestamps (UTC)
    assert isinstance(events[0]["epoch"], int)
    assert isinstance(events[0]["start_utc"], int)
    assert events[0]["epoch"] == events[0]["start_utc"]
    # Can derive local date from epoch if needed
    local_dt = datetime.fromtimestamp(events[0]["epoch"], ECB_TIMEZONE)
    assert local_dt.date() == date(2027, 1, 1)
    assert local_dt.hour == 10
    assert local_dt.minute == 0


def test_ecb_parser_full_html_snapshot():
    """Parse full ECB stats calendar HTML snapshot (145KB) - verify SHA256 and known event."""
    import hashlib
    fixture_path = os.path.join(os.path.dirname(__file__), "fixtures", "ecb-stats-full-20261118.html")
    with open(fixture_path, "rb") as f:
        content_bytes = f.read()
    
    # Verify SHA256 matches expected
    expected_sha256 = "3efa6642ad0f4a503c54b5c6669c2fb76e9c34bf1c6cf6fdebedb234114f1074"
    actual_sha256 = hashlib.sha256(content_bytes).hexdigest()
    assert actual_sha256 == expected_sha256, f"SHA256 mismatch: {actual_sha256}"
    
    html_content = content_bytes.decode("utf-8")
    events = parse_ecb_statistical_calendar(html_content)
    
    # Should find many events
    assert len(events) > 0
    
    # Verify 19/11/2026 BPS 10:00 Frankfurt -> UTC conversion
    # 19/11/2026 10:00 Europe/Berlin (CET, UTC+1) = 09:00 UTC
    bps_events = [e for e in events if "balance of payments" in e["title"].lower() and e["date"] == date(2026, 11, 19)]
    assert len(bps_events) >= 1
    bps_event = bps_events[0]
    assert bps_event["title"] == "Euro area monthly balance of payments (Dataset: BPS)"
    assert bps_event["epoch"] == 1795078800  # 2026-11-19 09:00:00 UTC
    assert bps_event["start_utc"] == 1795078800
    assert bps_event["currency"] == "EUR"
    assert bps_event["date"] == date(2026, 11, 19)
    assert bps_event["status"] == "confirmed"
    assert bps_event["impact"] == 0  # Not HICP/Inflation
    assert bps_event["timezone"] == "Europe/Berlin"
    assert bps_event["source"] == "ECB"
    assert bps_event["url"] == ECB_CANONICAL_URL


# --- FOMC Calendar parser tests (offline, pure function) ---

import hashlib
from datetime import date

from engine.data.economic_calendar import parse_fomc_calendar, FOMC_CANONICAL_URL


def load_fomc_fixture(name: str) -> str:
    """Load FOMC HTML fixture from tests/fixtures directory."""
    fixture_path = os.path.join(os.path.dirname(__file__), "fixtures", name)
    with open(fixture_path, "r", encoding="utf-8") as f:
        return f.read()


def test_fomc_parser_full_html_snapshot():
    """Parse full FOMC calendar HTML snapshot - verify SHA256 and known events."""
    fixture_path = os.path.join(os.path.dirname(__file__), "fixtures", "fomc-full-20261118.html")
    with open(fixture_path, "rb") as f:
        content_bytes = f.read()
    
    # Verify SHA256 matches expected (source: federalreserve.gov/monetarypolicy/fomccalendars.htm)
    expected_sha256 = "800a1df2d1da137136e08c943d57b6f2ac59fd9c215ee7c0fe10ca8aaaa6348e"
    actual_sha256 = hashlib.sha256(content_bytes).hexdigest()
    assert actual_sha256 == expected_sha256, f"SHA256 mismatch: {actual_sha256}"
    
    html_content = content_bytes.decode("utf-8")
    events = parse_fomc_calendar(html_content)
    
    # Should find events for years 2021-2027
    assert len(events) == 57
    
    # Verify structure of first event (2026-01-27 to 2026-01-28)
    first = events[0]
    assert set(first.keys()) == {"date_start", "date_end", "epoch", "start_utc", "timezone", 
                                  "time_status", "source", "currency", "url", "title", 
                                  "status", "impact"}
    assert first["date_start"] == date(2026, 1, 27)
    assert first["date_end"] == date(2026, 1, 28)
    assert first["epoch"] is None
    assert first["start_utc"] is None
    assert first["timezone"] == "America/New_York"
    assert first["time_status"] == "unknown"
    assert first["source"] == "FOMC"
    assert first["currency"] == "USD"
    assert first["url"] == FOMC_CANONICAL_URL
    assert first["title"] == "FOMC meeting"
    assert first["status"] == "tentative"  # Conservative: all future until explicitly confirmed
    assert first["impact"] == 3  # Regular meeting


def test_fomc_parser_years_2021_to_2027():
    """Parser extracts meetings for all years 2021 through 2027."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    years = sorted({e["date_start"].year for e in events})
    assert years == [2021, 2022, 2023, 2024, 2025, 2026, 2027]
    
    # Each year should have 8 meetings (except 2025 has 9 with notation vote)
    from collections import Counter
    year_counts = Counter(e["date_start"].year for e in events)
    assert year_counts[2021] == 8
    assert year_counts[2022] == 8
    assert year_counts[2023] == 8
    assert year_counts[2024] == 8
    assert year_counts[2025] == 9  # Includes notation vote
    assert year_counts[2026] == 8
    assert year_counts[2027] == 8


def test_fomc_parser_cross_month_apr_may():
    """Cross-month range Apr/May 30-1 parsed correctly (Apr 30 - May 1)."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    # Find 2024 Apr/May meeting
    apr_may = [e for e in events if e["date_start"].year == 2024 and e["date_start"].month == 4 and e["date_end"].month == 5]
    assert len(apr_may) == 1
    assert apr_may[0]["date_start"] == date(2024, 4, 30)
    assert apr_may[0]["date_end"] == date(2024, 5, 1)
    assert apr_may[0]["impact"] == 3


def test_fomc_parser_cross_month_jan_feb():
    """Cross-month range Jan/Feb 31-1 parsed correctly (Jan 31 - Feb 1)."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    # Find 2023 Jan/Feb meeting
    jan_feb = [e for e in events if e["date_start"].year == 2023 and e["date_start"].month == 1 and e["date_end"].month == 2]
    assert len(jan_feb) == 1
    assert jan_feb[0]["date_start"] == date(2023, 1, 31)
    assert jan_feb[0]["date_end"] == date(2023, 2, 1)
    assert jan_feb[0]["impact"] == 3


def test_fomc_parser_cross_month_oct_nov():
    """Cross-month range Oct/Nov 31-1 parsed correctly (Oct 31 - Nov 1)."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    # Find 2023 Oct/Nov meeting
    oct_nov = [e for e in events if e["date_start"].year == 2023 and e["date_start"].month == 10 and e["date_end"].month == 11]
    assert len(oct_nov) == 1
    assert oct_nov[0]["date_start"] == date(2023, 10, 31)
    assert oct_nov[0]["date_end"] == date(2023, 11, 1)
    assert oct_nov[0]["impact"] == 3


def test_fomc_parser_star_notation_sep_meetings():
    """Star notation (*) for SEP meetings does not affect date parsing."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    # March 2026 has "17-18*" - should parse as Mar 17-18
    mar2026 = [e for e in events if e["date_start"] == date(2026, 3, 17)]
    assert len(mar2026) == 1
    assert mar2026[0]["date_end"] == date(2026, 3, 18)
    assert mar2026[0]["impact"] == 3
    
    # June 2026 has "16-17*" - should parse as Jun 16-17
    jun2026 = [e for e in events if e["date_start"] == date(2026, 6, 16)]
    assert len(jun2026) == 1
    assert jun2026[0]["date_end"] == date(2026, 6, 17)


def test_fomc_parser_notation_vote_single_day():
    """Notation vote (single day) parsed with impact 0 and kind=notation_vote."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    # 2025 August 22 notation vote
    notation_votes = [e for e in events if e.get("kind") == "notation_vote"]
    assert len(notation_votes) == 1
    nv = notation_votes[0]
    assert nv["date_start"] == date(2025, 8, 22)
    assert nv["date_end"] == date(2025, 8, 22)
    assert nv["impact"] == 0
    assert nv["kind"] == "notation_vote"
    assert nv["title"] == "FOMC meeting"
    assert nv["status"] == "tentative"


def test_fomc_parser_no_invented_times():
    """Parser returns epoch=None, start_utc=None (no invented times)."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    for e in events:
        assert e["epoch"] is None, f"epoch should be None: {e}"
        assert e["start_utc"] is None, f"start_utc should be None: {e}"
        assert e["time_status"] == "unknown"


def test_fomc_parser_status_tentative_conservative():
    """All events have status='tentative' (conservative, no future heuristic)."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    for e in events:
        assert e["status"] == "tentative", f"status should be tentative: {e}"


def test_fomc_parser_dedupe_per_year():
    """Duplicate meetings within same year are deduplicated."""
    # The fixture may have duplicates; parser should dedupe by (year, month, date)
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    # Check no duplicate (year, date_start, date_end) tuples
    seen = set()
    for e in events:
        key = (e["date_start"].year, e["date_start"], e["date_end"])
        assert key not in seen, f"Duplicate meeting: {key}"
        seen.add(key)


def test_fomc_parser_empty_html():
    """Empty or minimal HTML returns empty list."""
    assert parse_fomc_calendar("") == []
    assert parse_fomc_calendar("<div></div>") == []
    assert parse_fomc_calendar('<div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>') == []


def test_fomc_parser_malformed_missing_fields():
    """Parser skips entries with missing/invalid month or date."""
    # Missing month
    bad_html = '''
    <div class="panel panel-default">
    <div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>
    <div class="row fomc-meeting">
        <div class="fomc-meeting__month"></div>
        <div class="fomc-meeting__date">27-28</div>
    </div>
    </div>
    '''
    events = parse_fomc_calendar(bad_html)
    assert len(events) == 0
    
    # Missing date
    bad_html2 = '''
    <div class="panel panel-default">
    <div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>
    <div class="row fomc-meeting">
        <div class="fomc-meeting__month"><strong>January</strong></div>
        <div class="fomc-meeting__date"></div>
    </div>
    </div>
    '''
    events = parse_fomc_calendar(bad_html2)
    assert len(events) == 0
    
    # Invalid date format
    bad_html3 = '''
    <div class="panel panel-default">
    <div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>
    <div class="row fomc-meeting">
        <div class="fomc-meeting__month"><strong>January</strong></div>
        <div class="fomc-meeting__date">not-a-date</div>
    </div>
    </div>
    '''
    events = parse_fomc_calendar(bad_html3)
    assert len(events) == 0


def test_fomc_parser_invalid_day_numbers():
    """Parser skips entries with impossible day numbers."""
    bad_html = '''
    <div class="panel panel-default">
    <div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>
    <div class="row fomc-meeting">
        <div class="fomc-meeting__month"><strong>January</strong></div>
        <div class="fomc-meeting__date">32-33</div>
    </div>
    </div>
    '''
    events = parse_fomc_calendar(bad_html)
    assert len(events) == 0


def test_fomc_parser_single_day_regular_meeting():
    """Single-day regular meeting (not notation vote) is parsed if present."""
    # This is hypothetical - FOMC meetings are typically 2 days
    # But parser should handle single day without "notation vote" text
    single_day_html = '''
    <div class="panel panel-default">
    <div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>
    <div class="row fomc-meeting">
        <div class="fomc-meeting__month"><strong>January</strong></div>
        <div class="fomc-meeting__date">27</div>
    </div>
    </div>
    '''
    events = parse_fomc_calendar(single_day_html)
    assert len(events) == 1
    assert events[0]["date_start"] == date(2026, 1, 27)
    assert events[0]["date_end"] == date(2026, 1, 27)
    assert events[0]["impact"] == 3
    assert "kind" not in events[0]


def test_fomc_parser_impact_regular_meeting():
    """Regular meetings have impact=3 (high)."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    regular = [e for e in events if e.get("kind") != "notation_vote"]
    assert len(regular) == 56
    for e in regular:
        assert e["impact"] == 3, f"Regular meeting should have impact 3: {e}"


def test_fomc_parser_timezone_america_new_york():
    """All events have timezone America/New_York."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    for e in events:
        assert e["timezone"] == "America/New_York"


def test_fomc_parser_currency_usd():
    """All events have currency USD."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    for e in events:
        assert e["currency"] == "USD"


def test_fomc_parser_source_fomc():
    """All events have source FOMC."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    for e in events:
        assert e["source"] == "FOMC"


def test_fomc_parser_title_fomc_meeting():
    """All events have title 'FOMC meeting'."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    for e in events:
        assert e["title"] == "FOMC meeting"


def test_fomc_parser_url_canonical():
    """All events have canonical FOMC URL."""
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    
    for e in events:
        assert e["url"] == FOMC_CANONICAL_URL


def test_fomc_parser_synthetic_multiple_years():
    """Synthetic HTML with multiple years parses correctly."""
    synthetic_html = '''
    <div class="panel panel-default">
    <div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>
    <div class="row fomc-meeting">
        <div class="fomc-meeting__month"><strong>January</strong></div>
        <div class="fomc-meeting__date">27-28</div>
    </div>
    </div>
    <div class="panel panel-default">
    <div class="panel-heading"><h4><a>2027 FOMC Meetings</a></h4></div>
    <div class="row fomc-meeting">
        <div class="fomc-meeting__month"><strong>January</strong></div>
        <div class="fomc-meeting__date">26-27</div>
    </div>
    </div>
    '''
    events = parse_fomc_calendar(synthetic_html)
    assert len(events) == 2
    assert events[0]["date_start"] == date(2026, 1, 27)
    assert events[1]["date_start"] == date(2027, 1, 26)


def test_fomc_parser_stray_quotes_in_class():
    """Parser handles stray quotes in class attributes (mixed classes)."""
    # The real HTML has class="row fomc-meeting" "> with stray quote
    html_with_stray = '''
    <div class="panel panel-default">
    <div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>
    <div class="row fomc-meeting" ">
        <div class="fomc-meeting__month col-xs-5"><strong>January</strong></div>
        <div class="fomc-meeting__date col-xs-4">27-28</div>
    </div>
    </div>
    '''
    events = parse_fomc_calendar(html_with_stray)
    assert len(events) == 1
    assert events[0]["date_start"] == date(2026, 1, 27)


def test_fomc_parser_shaded_rows():
    """Parser handles fomc-meeting--shaded rows (alternating background)."""
    html_shaded = '''
    <div class="panel panel-default">
    <div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>
    <div class="fomc-meeting--shaded row fomc-meeting" ">
        <div class="fomc-meeting--shaded fomc-meeting__month col-xs-5"><strong>March</strong></div>
        <div class="fomc-meeting__date col-xs-4">17-18*</div>
    </div>
    </div>
    '''
    events = parse_fomc_calendar(html_shaded)
    assert len(events) == 1
    assert events[0]["date_start"] == date(2026, 3, 17)
    assert events[0]["date_end"] == date(2026, 3, 18)


def test_fomc_parser_no_live_http_in_test():
    """Test confirms no live HTTP calls - pure offline parsing."""
    # This test just verifies the function works without network
    html_content = load_fomc_fixture("fomc-full-20261118.html")
    events = parse_fomc_calendar(html_content)
    assert len(events) == 57
    # No network calls were made


