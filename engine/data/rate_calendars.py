"""Official policy calendars, date-level research context, never precise blackout."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
import re

FED_URL = 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'
BCB_URL = 'https://www.bcb.gov.br/api/exportarics/sitebcb/agendaics?lista=Reuni%C3%B5es+do+Copom'
ECB_URL = 'https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html'
MAX_BYTES = 1_048_576

@dataclass(frozen=True)
class PolicyDate:
    source: str
    source_url: str
    credit: str
    meeting_date: str
    timezone: str
    fetched_ts: int
    phase: str = 'meeting_day'
    time_granularity: str = 'day'
    exact_release_ts: None = None
    forecast: None = None
    research_only: bool = True
    automatic_blackout_eligible: bool = False

class _Text(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.skip=0
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style'): self.skip += 1
        if tag in ('div','p','h4','tr','li','br'): self.parts.append(' ')
    def handle_endtag(self, tag):
        if tag in ('script','style'): self.skip=max(0,self.skip-1)
        self.parts.append(' ')
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)

def text(body: str) -> str:
    if len(body.encode()) > MAX_BYTES: raise ValueError('calendar body exceeds limit')
    parser=_Text(); parser.feed(body)
    return re.sub(r'\s+', ' ', ''.join(parser.parts))

def _row(source, url, credit, d, zone, fetched, phase='meeting_day'):
    if type(fetched) is not int or fetched <= 0: raise ValueError('fetched_ts required')
    return PolicyDate(source,url,credit,d.isoformat(),zone,fetched,phase)

def parse_fed(body: str, *, fetched_ts: int) -> list[PolicyDate]:
    value=text(body); rows=[]
    months='January February March April May June July August September October November December'.split()
    sections=list(re.finditer(r'\b(20\d{2}) FOMC Meetings\b',value))
    for i,section in enumerate(sections):
        year=int(section.group(1)); end=sections[i+1].start() if i+1<len(sections) else len(value)
        chunk=value[section.end():end].split('Note: A two-day meeting')[0]
        pattern=r'(?<![/A-Za-z])('+'|'.join(months)+r')\s+(\d{1,2})\s*-\s*(\d{1,2})\b'
        for hit in re.finditer(pattern,chunk):
            month=months.index(hit.group(1))+1; first,last=int(hit.group(2)),int(hit.group(3))
            if last-first != 1: raise ValueError('unexpected Fed meeting span')
            for day in (first,last):
                rows.append(_row('fed',FED_URL,'Source: Board of Governors of the Federal Reserve System',date(year,month,day),'America/New_York',fetched_ts,'decision_day' if day==last else 'meeting_day'))
    if not rows: raise ValueError('Fed calendar shape unrecognized')
    return sorted(set(rows),key=lambda x:x.meeting_date)

def parse_copom(body: str, *, fetched_ts: int) -> list[PolicyDate]:
    if len(body.encode())>MAX_BYTES: raise ValueError('calendar body exceeds limit')
    rows=[]
    for event in re.findall(r'BEGIN:VEVENT(.*?)END:VEVENT',body,re.S):
        if not re.search(r'SUMMARY:.*Copom',event,re.I): continue
        hit=re.search(r'DTSTART(?:;TZID=America/Sao_Paulo|;VALUE=DATE)?:([0-9]{8})(?:T[0-9]{6})?(?:\s|$)',event)
        if not hit: raise ValueError('unexpected Copom date/time')
        raw=hit.group(1); d=date(int(raw[:4]),int(raw[4:6]),int(raw[6:8]))
        rows.append(_row('bcb',BCB_URL,'Fonte: Banco Central do Brasil',d,'America/Sao_Paulo',fetched_ts))
    if not rows: raise ValueError('Copom calendar shape unrecognized')
    return sorted(set(rows),key=lambda x:x.meeting_date)

def parse_ecb(body: str, *, fetched_ts: int) -> list[PolicyDate]:
    value=text(body); rows=[]
    for match in re.finditer(r'(\d{2})/(\d{2})/(20\d{2})\s*:?\s*(.*?)(?=\d{2}/\d{2}/20\d{2}|$)',value):
        desc=match.group(4).lower()
        if 'monetary policy meeting' not in desc or 'non-monetary' in desc or 'followed by press conference' not in desc: continue
        day,month,year=map(int,match.group(1,2,3))
        rows.append(_row('ecb',ECB_URL,'Source: European Central Bank',date(year,month,day),'Europe/Berlin',fetched_ts,'decision_day'))
    if not rows: raise ValueError('ECB calendar shape unrecognized')
    return sorted(set(rows),key=lambda x:x.meeting_date)
