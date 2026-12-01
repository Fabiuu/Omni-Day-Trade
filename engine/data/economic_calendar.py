"""Coletor interno do espelho semanal do calendário ForexFactory + parser ECB Statistical Calendar + parser FOMC Calendar."""
from __future__ import annotations

import html
import asyncio
import html.entities
import re
import time
from datetime import datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET
from datetime import date

FOMC_CANONICAL_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"

FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.xml"
REFRESH_INTERVAL_S = 3600
USER_AGENT = "OmniDayT/1.0 (personal demo project)"
IMPACTS = {"low": 1, "medium": 2, "high": 3, "holiday": 0}

ECB_CANONICAL_URL = "https://www.ecb.europa.eu/press/calendars/statscal/html/index.en.html"
ECB_TIMEZONE = ZoneInfo("Europe/Berlin")
HICP_KEYWORDS = ("HICP", "Inflation", "Harmonised Index of Consumer Prices")


# Month name to number mapping
_MONTH_MAP = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}

# Cross-month abbreviations (e.g., "Jan/Feb", "Apr/May")
_CROSS_MONTH_MAP = {
    "jan/feb": (1, 2),
    "feb/mar": (2, 3),
    "mar/apr": (3, 4),
    "apr/may": (4, 5),
    "may/jun": (5, 6),
    "jun/jul": (6, 7),
    "jul/aug": (7, 8),
    "aug/sep": (8, 9),
    "sep/oct": (9, 10),
    "oct/nov": (10, 11),
    "nov/dec": (11, 12),
}


class _FOMCCalendarHTMLParser(HTMLParser):
    """Parse FOMC calendar HTML using stdlib HTMLParser (no BeautifulSoup)."""
    
    def __init__(self) -> None:
        super().__init__()
        self._tag_stack = []
        self._class_stack = []
        self._in_panel_heading = False
        self._in_h4 = False
        self._in_a = False
        self._current_year = None
        self._in_fomc_meeting = False
        self._in_month_div = False
        self._in_date_div = False
        self._current_month = ""
        self._current_date = ""
        self._data_buffer = []
        self._meetings = []  # list of (year, month_text, date_text)
        self._seen_keys = set()  # for deduping per year
        
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str]]) -> None:
        self._tag_stack.append(tag)
        attrs_dict = dict(attrs)
        class_attr = attrs_dict.get("class", "")
        self._class_stack.append(class_attr)
        
        # Detect panel-heading with h4 > a for year (e.g., "2026 FOMC Meetings")
        if tag == "div" and "panel-heading" in class_attr.split():
            self._in_panel_heading = True
        elif self._in_panel_heading and tag == "h4":
            self._in_h4 = True
        elif self._in_h4 and tag == "a":
            self._in_a = True
            self._data_buffer = []
        
        # Detect fomc-meeting row
        if tag == "div" and "fomc-meeting" in class_attr.split():
            self._in_fomc_meeting = True
            self._current_month = ""
            self._current_date = ""
        elif self._in_fomc_meeting and tag == "div":
            classes = class_attr.split()
            if "fomc-meeting__month" in classes:
                self._in_month_div = True
                self._data_buffer = []
            elif "fomc-meeting__date" in classes:
                self._in_date_div = True
                self._data_buffer = []
    
    def handle_endtag(self, tag: str) -> None:
        if self._tag_stack and self._tag_stack[-1] == tag:
            self._tag_stack.pop()
        if self._class_stack:
            self._class_stack.pop()
        
        if self._in_a and tag == "a":
            self._in_a = False
            year_text = "".join(self._data_buffer).strip()
            # Extract year from "2026 FOMC Meetings"
            match = re.search(r'\b(20\d{2})\b', year_text)
            if match:
                self._current_year = int(match.group(1))
        elif self._in_h4 and tag == "h4":
            self._in_h4 = False
        elif self._in_panel_heading and tag == "div":
            self._in_panel_heading = False
        
        if self._in_month_div and tag == "div":
            self._in_month_div = False
            self._current_month = "".join(self._data_buffer).strip()
        elif self._in_date_div and tag == "div":
            self._in_date_div = False
            self._current_date = "".join(self._data_buffer).strip()
            # When we have both month and date, record the meeting
            if self._current_year and self._current_month and self._current_date:
                key = (self._current_year, self._current_month.lower(), self._current_date.lower())
                if key not in self._seen_keys:
                    self._seen_keys.add(key)
                    self._meetings.append((self._current_year, self._current_month, self._current_date))
        elif self._in_fomc_meeting and tag == "div":
            # Check if this closes the fomc-meeting row
            if "fomc-meeting" in (self._class_stack[-1] if self._class_stack else ""):
                self._in_fomc_meeting = False
    
    def handle_data(self, data: str) -> None:
        if self._in_a or self._in_month_div or self._in_date_div:
            self._data_buffer.append(data)
    
    def handle_entityref(self, name: str) -> None:
        if self._in_a or self._in_month_div or self._in_date_div:
            try:
                self._data_buffer.append(chr(html.entities.html5[name]))
            except (KeyError, ValueError):
                self._data_buffer.append(f"&{name};")
    
    def handle_charref(self, name: str) -> None:
        if self._in_a or self._in_month_div or self._in_date_div:
            try:
                if name.startswith('x'):
                    self._data_buffer.append(chr(int(name[1:], 16)))
                else:
                    self._data_buffer.append(chr(int(name)))
            except ValueError:
                self._data_buffer.append(f"&#{name};")
    
    def get_meetings(self) -> list[tuple]:
        return self._meetings


def _parse_fomc_date_range(year: int, month_text: str, date_text: str) -> list[dict]:
    """Parse a single meeting's month and date into date_start/date_end dicts."""
    results = []
    
    month_text_lower = month_text.lower().strip()
    date_text_lower = date_text.lower().strip()
    
    # Check for notation vote
    is_notation_vote = "notation vote" in date_text_lower
    
    # Clean date text: remove star, "notation vote", parentheses
    clean_date = re.sub(r'\*', '', date_text_lower)
    clean_date = re.sub(r'\(notation vote\)', '', clean_date)
    clean_date = re.sub(r'notation vote', '', clean_date)
    clean_date = clean_date.strip()
    
    # Parse month(s)
    if month_text_lower in _CROSS_MONTH_MAP:
        start_month, end_month = _CROSS_MONTH_MAP[month_text_lower]
    elif month_text_lower in _MONTH_MAP:
        start_month = end_month = _MONTH_MAP[month_text_lower]
    else:
        # Unknown month, skip
        return results
    
    date_start = None
    date_end = None
    
    # Parse date range
    if "-" in clean_date:
        parts = clean_date.split("-")
        if len(parts) == 2:
            try:
                start_day = int(parts[0].strip())
                end_day = int(parts[1].strip())
            except ValueError:
                return results
            
            # Handle cross-month: if end_day < start_day, it crosses to next month
            if end_day < start_day:
                # Cross-month case (e.g., Apr 30 - May 1, Jan 31 - Feb 1)
                try:
                    date_start = date(year, start_month, start_day)
                    date_end = date(year, end_month, end_day)
                except ValueError:
                    return results
            else:
                # Same month
                try:
                    date_start = date(year, start_month, start_day)
                    date_end = date(year, start_month, end_day)
                except ValueError:
                    return results
        else:
            return results
    else:
        # Single day (notation vote)
        try:
            day = int(clean_date.strip())
            date_start = date(year, start_month, day)
            date_end = date_start
        except ValueError:
            return results
    
    # Validate dates
    if date_start is None or date_end is None:
        return results
    if date_start > date_end:
        return results
    
    # Build event dict
    event = {
        "date_start": date_start,
        "date_end": date_end,
        "epoch": None,
        "start_utc": None,
        "timezone": "America/New_York",
        "time_status": "unknown",
        "source": "FOMC",
        "currency": "USD",
        "url": FOMC_CANONICAL_URL,
        "title": "FOMC meeting",
        "status": "tentative",  # Conservative: all future until explicitly confirmed
        "impact": 0 if is_notation_vote else 3,
    }
    if is_notation_vote:
        event["kind"] = "notation_vote"
    
    results.append(event)
    return results


def parse_fomc_calendar(html_content: str) -> list[dict]:
    """
    Parse FOMC calendar HTML (offline, pure function).
    
    Returns list of dicts with keys:
    - date_start: datetime.date (first day of meeting)
    - date_end: datetime.date (last day of meeting)
    - epoch: None (no times in source)
    - start_utc: None (no times in source)
    - timezone: "America/New_York"
    - time_status: "unknown"
    - source: "FOMC"
    - currency: "USD"
    - url: canonical FOMC calendar URL
    - title: "FOMC meeting"
    - status: "tentative" (conservative - all future until explicitly confirmed)
    - impact: 3 for regular meeting, 0 for notation vote
    - kind: "notation_vote" (only for notation votes)
    """
    parser = _FOMCCalendarHTMLParser()
    parser.feed(html_content)
    meetings = parser.get_meetings()
    
    events = []
    for year, month_text, date_text in meetings:
        events.extend(_parse_fomc_date_range(year, month_text, date_text))
    
    return events


class _ECBCalendarHTMLParser(HTMLParser):
    """Parse ECB statistical calendar HTML (definition-list dl/dt/dd)."""
    
    def __init__(self) -> None:
        super().__init__()
        self._in_definition_list = False
        self._in_dl = False
        self._in_dt = False
        self._in_dd = False
        self._current_dt = ""
        self._current_dd = ""
        self._dt_dd_pairs = []  # list of (dt_text, dd_text)
        self._data_buffer = []
        self._tag_stack = []
    
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str]]) -> None:
        self._tag_stack.append(tag)
        attrs_dict = dict(attrs)
        
        # Check for class token membership: "definition-list" may have modifiers like "-zebra -filter"
        if tag == "div" and "definition-list" in attrs_dict.get("class", "").split():
            self._in_definition_list = True
        elif self._in_definition_list and tag == "dl":
            self._in_dl = True
        elif self._in_dl and tag == "dt":
            self._in_dt = True
            self._data_buffer = []
        elif self._in_dl and tag == "dd":
            self._in_dd = True
            self._data_buffer = []
        elif (self._in_dt or self._in_dd) and tag == "br":
            # Treat <br> as newline in dt or dd content
            self._data_buffer.append("\n")
    
    def handle_endtag(self, tag: str) -> None:
        if self._tag_stack and self._tag_stack[-1] == tag:
            self._tag_stack.pop()
        
        if self._in_dt and tag == "dt":
            self._in_dt = False
            self._current_dt = "".join(self._data_buffer).strip()
        elif self._in_dd and tag == "dd":
            self._in_dd = False
            self._current_dd = "".join(self._data_buffer).strip()
            # Pair complete
            if self._current_dt or self._current_dd:
                self._dt_dd_pairs.append((self._current_dt, self._current_dd))
            self._current_dt = ""
            self._current_dd = ""
        elif self._in_dl and tag == "dl":
            self._in_dl = False
        elif tag == "div" and self._in_definition_list:
            self._in_definition_list = False
    
    def handle_data(self, data: str) -> None:
        if self._in_dt or self._in_dd:
            self._data_buffer.append(data)
    
    def handle_entityref(self, name: str) -> None:
        """Handle HTML entity references like &nbsp;"""
        if self._in_dt or self._in_dd:
            try:
                self._data_buffer.append(chr(html.entities.html5[name]))
            except (KeyError, ValueError):
                self._data_buffer.append(f"&{name};")
    
    def handle_charref(self, name: str) -> None:
        """Handle numeric character references like &#160;"""
        if self._in_dt or self._in_dd:
            try:
                if name.startswith('x'):
                    self._data_buffer.append(chr(int(name[1:], 16)))
                else:
                    self._data_buffer.append(chr(int(name)))
            except ValueError:
                self._data_buffer.append(f"&#{name};")
    
    def get_pairs(self) -> list[tuple[str, str]]:
        return self._dt_dd_pairs




def _clean_title(title: str) -> str:
    """Clean title: decode any remaining HTML entities, collapse whitespace.
    HTMLParser.convert_charrefs (default True) already decodes most entities;
    html.unescape handles any leftover (e.g., & in text nodes)."""
    title = html.unescape(title)
    title = re.sub(r'\s+', ' ', title)
    return title.strip()



def parse_ecb_statistical_calendar(html_content: str) -> list[dict]:
    """
    Parse ECB Statistical Calendar HTML (offline, pure function).
    
    Returns list of dicts with keys:
    - title: event title (first line of dd, before <br>)
    - epoch: UTC timestamp (int) = start_utc
    - start_utc: same as epoch
    - currency: "EUR"
    - source: "ECB"
    - url: canonical ECB stats calendar URL
    - timezone: "Europe/Berlin"
    - status: "confirmed" or "tentative"
    - impact: 3 for HICP/Inflation events, 0 otherwise
    - date: local date as datetime.date object
    """
    parser = _ECBCalendarHTMLParser()
    parser.feed(html_content)
    pairs = parser.get_pairs()
    
    events = []
    for dt_text, dd_text in pairs:
        # Parse dt: "DD/MM/YYYY HH:MM" possibly with "Tentative" on new line
        dt_lines = [line.strip() for line in dt_text.split("\n") if line.strip()]
        if not dt_lines:
            continue
        
        # First line should be date/time
        datetime_str = dt_lines[0]
        # Check for tentative status in any line
        status = "tentative" if any("tentative" in line.lower() for line in dt_lines) else "confirmed"
        
        # Parse date/time: DD/MM/YYYY HH:MM
        try:
            # Handle format like "02/11/2026 10:00"
            dt = datetime.strptime(datetime_str, "%d/%m/%Y %H:%M")
        except ValueError:
            # Invalid date/time format, skip
            continue
        
        # Apply Europe/Berlin timezone (handles DST automatically)
        dt = dt.replace(tzinfo=ECB_TIMEZONE)
        epoch = int(dt.timestamp())
        
        # Parse dd: first non-empty, non-reference-period line is title
        dd_lines = [line.strip() for line in dd_text.split("\n") if line.strip()]
        if not dd_lines:
            continue
        
        # Find first line that is not a reference period
        title = None
        for line in dd_lines:
            if not line.lower().startswith("reference period:"):
                title = line
                break
        
        if not title:
            continue
        
        # Clean title (handle bare & etc.)
        title = _clean_title(title)
        
        if not title:
            continue
        
        # Determine impact: HIGH (3) only for HICP/Inflation
        impact = 3 if any(keyword.lower() in title.lower() for keyword in HICP_KEYWORDS) else 0
        
        event = {
            "title": title,
            "epoch": epoch,
            "start_utc": epoch,
            "currency": "EUR",
            "source": "ECB",
            "url": ECB_CANONICAL_URL,
            "timezone": "Europe/Berlin",
            "status": status,
            "impact": impact,
            "date": dt.astimezone(ECB_TIMEZONE).date(),
        }
        events.append(event)
    
    return events


class EconomicCalendarCollector:
    def __init__(self, conn, http_client, timezone: str = "America/New_York") -> None:
        self.conn = conn
        self.http_client = http_client
        self.timezone = ZoneInfo(timezone)
        self._last_refresh = None
        
        # Create table first (with start_utc column)
        self.conn.execute("""CREATE TABLE IF NOT EXISTS economic_calendar_events (
            epoch INTEGER NOT NULL, currency TEXT NOT NULL, title TEXT NOT NULL,
            impact INTEGER NOT NULL, start_utc INTEGER NOT NULL,
            PRIMARY KEY (epoch, currency, title))""")
        
        # Idempotent schema migration: add start_utc column if not exists (legacy DB)
        self._migrate_schema()
        
        self.conn.commit()

    def _migrate_schema(self) -> None:
        """Idempotent migration: add start_utc column and backfill from epoch."""
        # Check if start_utc column exists
        cols = [row[1] for row in self.conn.execute("PRAGMA table_info(economic_calendar_events)").fetchall()]
        if "start_utc" not in cols:
            # Add column with default from epoch (legacy data backfill)
            self.conn.execute("ALTER TABLE economic_calendar_events ADD COLUMN start_utc INTEGER NOT NULL DEFAULT 0")
            # Backfill: start_utc = epoch (verified timestamp source, no invented time)
            self.conn.execute("UPDATE economic_calendar_events SET start_utc = epoch WHERE start_utc = 0")
            self.conn.commit()
        # Create index on start_utc after migration (idempotent)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_eco_cal_start_utc ON economic_calendar_events(start_utc)")
        self.conn.commit()

    async def refresh(self) -> list[dict[str, int | str]]:
        now = time.monotonic()
        if self._last_refresh is not None and now - self._last_refresh < REFRESH_INTERVAL_S:
            return self.events_between(0, 2**63 - 1)
        response = await self.http_client.get(FEED_URL, headers={"User-Agent": USER_AGENT})
        response.raise_for_status()
        content = response.content
        if isinstance(content, bytes):
            content = content.decode("windows-1252")
        root = ET.fromstring(content)
        events = []
        for node in root.findall(".//event"):
            values = {name: (node.findtext(name) or "").strip() for name in
                      ("title", "country", "date", "time", "impact")}
            impact = IMPACTS.get(values["impact"].casefold())
            if not values["title"] or not values["country"] or not values["date"] or impact is None:
                continue
            try:
                if not values["time"] or values["time"].casefold() in {"all day", "tentative"}:
                    continue
                local = datetime.strptime(values["date"] + " " + values["time"], "%m-%d-%Y %I:%M%p").replace(tzinfo=self.timezone)
            except ValueError:
                continue
            epoch = int(local.timestamp())
            item = {"title": values["title"], "impact": impact,
                    "epoch": epoch, "currency": values["country"].upper()}
            events.append(item)
        self.conn.executemany(
            "INSERT OR IGNORE INTO economic_calendar_events(epoch,currency,title,impact,start_utc) VALUES(?,?,?,?,?)",
            [(e["epoch"], e["currency"], e["title"], e["impact"], e["epoch"]) for e in events]
        )
        self.conn.commit()
        self._last_refresh = time.monotonic()
        return events

    def events_between(self, start_epoch: int, end_epoch: int) -> list[dict[str, int | str]]:
        rows = self.conn.execute("SELECT title,impact,epoch,currency FROM economic_calendar_events WHERE epoch>=? AND epoch<=? ORDER BY epoch",
                                 (start_epoch, end_epoch)).fetchall()
        return [dict(zip(("title", "impact", "epoch", "currency"), row)) for row in rows]


async def run_calendar_loop(collector: EconomicCalendarCollector,
                            interval_s: float = REFRESH_INTERVAL_S,
                            stop_event=None) -> None:
    while True:
        try:
            await collector.refresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        if stop_event is not None:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_s)
            except asyncio.TimeoutError:
                continue
            return
        await asyncio.sleep(interval_s)
