"""Offline BEA Release Schedule parser.

Pure function, no I/O, no network, stdlib only.
"""

from html.parser import HTMLParser
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from typing import Optional
import re


def _has_class_token(class_attr: str, token: str) -> bool:
    """Check if a class attribute contains a specific token."""
    return token in class_attr.split()


class _BEACalendarParser(HTMLParser):
    """HTMLParser scoped to the release-schedule-table."""

    def __init__(self):
        super().__init__()
        self._in_target_table = False
        self._target_table_depth = 0
        self._in_thead = False
        self._in_tbody = False
        self._in_tr = False
        self._in_td = False
        self._td_class = ""
        self._td_headers = ""
        self._in_div = False
        self._div_class = ""
        self._in_small = False
        self._small_class = ""
        self._current_year: Optional[int] = None
        self._current_date_str = ""
        self._current_time_str = ""
        self._current_title = ""
        self._events = []
        self._table_depth = 0
        self._collecting_title = False
        self._title_buffer = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]):
        attrs_dict = dict(attrs)

        if tag == "table":
            self._table_depth += 1
            if not self._in_target_table:
                table_id = attrs_dict.get("id", "")
                if table_id == "release-schedule-table":
                    self._in_target_table = True
                    self._target_table_depth = self._table_depth
            return

        if not self._in_target_table:
            return

        # Only process content inside the target table (at or below target depth)
        if self._table_depth < self._target_table_depth:
            return

        if tag == "thead":
            self._in_thead = True
            return
        if tag == "tbody":
            self._in_tbody = True
            return

        if tag == "tr":
            self._in_tr = True
            return

        if tag == "th" and self._in_thead:
            # Year header: "Year 2026" - data will be captured in handle_data
            return

        if tag == "td" and self._in_tbody:
            self._in_td = True
            self._td_class = attrs_dict.get("class", "")
            self._td_headers = attrs_dict.get("headers", "")
            # Check if this is the release-title cell
            if _has_class_token(self._td_class, "release-title"):
                self._collecting_title = True
                self._title_buffer = []
            return

        if tag == "div" and self._in_td:
            self._in_div = True
            self._div_class = attrs_dict.get("class", "")
            return

        if tag == "small" and self._in_td:
            self._in_small = True
            self._small_class = attrs_dict.get("class", "")
            return

    def handle_endtag(self, tag: str):
        if not self._in_target_table:
            if tag == "table":
                self._table_depth = max(0, self._table_depth - 1)
            return

        if tag == "table":
            self._table_depth -= 1
            if self._table_depth < self._target_table_depth:
                self._in_target_table = False
                self._target_table_depth = 0
            return

        if tag == "thead":
            self._in_thead = False
            return
        if tag == "tbody":
            self._in_tbody = False
            return

        if tag == "tr":
            # End of row - process collected data
            self._process_row()
            self._in_tr = False
            self._current_date_str = ""
            self._current_time_str = ""
            self._current_title = ""
            return

        if tag == "td":
            self._in_td = False
            self._td_class = ""
            self._td_headers = ""
            if self._collecting_title:
                self._current_title = "".join(self._title_buffer).strip()
                self._collecting_title = False
                self._title_buffer = []
            return

        if tag == "div":
            self._in_div = False
            self._div_class = ""
            return

        if tag == "small":
            self._in_small = False
            self._small_class = ""
            return

    def handle_data(self, data: str):
        if not self._in_target_table:
            return

        # Only process data inside the target table
        if self._table_depth < self._target_table_depth:
            return

        if self._in_thead and data.strip():
            # Extract year from "Year 2026"
            match = re.search(r"Year\s+(\d{4})", data.strip())
            if match:
                self._current_year = int(match.group(1))
            return

        if self._in_div and _has_class_token(self._div_class, "release-date"):
            self._current_date_str = data.strip()
            return

        if self._in_small and _has_class_token(self._small_class, "text-muted"):
            self._current_time_str = data.strip()
            return

        if self._collecting_title:
            self._title_buffer.append(data)

    def handle_entityref(self, name: str):
        if self._collecting_title:
            self._title_buffer.append(f"&{name};")

    def handle_charref(self, name: str):
        if self._collecting_title:
            self._title_buffer.append(f"&#{name};")

    def _process_row(self):
        """Process a complete row and add event if valid."""
        if not self._current_year:
            return  # No known year, skip

        if not self._current_date_str or not self._current_title:
            return  # Missing date or title, skip

        # Parse date: "November 18" + year
        try:
            month_day = self._current_date_str.strip()
            date_obj = datetime.strptime(f"{month_day} {self._current_year}", "%B %d %Y")
        except ValueError:
            return  # Invalid date, skip

        # Parse time if present and valid
        start_utc = None
        time_status = "time_unknown"
        epoch = None

        time_str = self._current_time_str.strip()
        if time_str and time_str.upper() != "TBD":
            try:
                # Parse time like "10:00 AM" or "8:30 AM"
                time_obj = datetime.strptime(time_str, "%I:%M %p")
                # Combine with date in America/New_York
                ny_tz = ZoneInfo("America/New_York")
                local_dt = datetime(
                    date_obj.year, date_obj.month, date_obj.day,
                    time_obj.hour, time_obj.minute, 0,
                    tzinfo=ny_tz
                )
                start_utc = local_dt.astimezone(timezone.utc)
                epoch = int(start_utc.timestamp())
                time_status = "scheduled"
            except ValueError:
                # Invalid time format
                pass

        # Build event dict
        event = {
            "source": "BEA",
            "currency": "USD",
            "url": "https://www.bea.gov/news/schedule",
            "title": self._current_title,
            "date_start": date_obj.strftime("%Y-%m-%d"),
            "date_end": date_obj.strftime("%Y-%m-%d"),
            "epoch": epoch,
            "start_utc": start_utc,
            "time_status": time_status,
            "time_source": "bea_schedule",
            "impact": 0,
        }
        self._events.append(event)


def parse_bea_calendar(html: str) -> list[dict]:
    """Parse BEA release schedule HTML into a list of event dicts.

    Args:
        html: Raw HTML string containing the release-schedule-table.

    Returns:
        List of event dictionaries with standardized fields.
        Empty list if table not found or no valid rows.
    """
    parser = _BEACalendarParser()
    parser.feed(html)
    return parser._events
