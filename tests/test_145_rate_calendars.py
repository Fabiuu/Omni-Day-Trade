import pytest
from engine.data.rate_calendars import parse_fed, parse_copom, parse_ecb


def test_fed_year_scope_and_date_granularity():
    rows=parse_fed('<h4>2026 FOMC Meetings</h4>December 8-9*<h4>2027 FOMC Meetings</h4>January 26-27',fetched_ts=100)
    assert [r.meeting_date for r in rows] == ['2026-12-08','2026-12-09','2027-01-26','2027-01-27']
    assert rows[1].phase == 'decision_day'
    assert all(r.exact_release_ts is None and not r.automatic_blackout_eligible for r in rows)


def test_copom_midnight_is_not_a_decision_timestamp():
    rows=parse_copom('BEGIN:VEVENT\nDTSTART;TZID=America/Sao_Paulo:20261209T000000\nSUMMARY:Reunião do Copom\nEND:VEVENT',fetched_ts=100)
    assert rows[0].meeting_date=='2026-12-09'
    assert rows[0].exact_release_ts is None and rows[0].phase=='meeting_day'


def test_ecb_filters_other_meetings():
    rows=parse_ecb('16/12/2026: monetary policy meeting (Day 1) 17/12/2026: monetary policy meeting (Day 2), followed by press conference 18/12/2026: non-monetary policy meeting',fetched_ts=100)
    assert [r.meeting_date for r in rows]==['2026-12-17']


@pytest.mark.parametrize('parser',[parse_fed,parse_copom,parse_ecb])
def test_unknown_shapes_fail_closed(parser):
    with pytest.raises(ValueError): parser('unrelated page',fetched_ts=100)


def test_offline_cli_preserves_actual_source_fetch_time(tmp_path):
    import json
    from scripts.normalize_rate_calendar import main
    src=tmp_path/'fed.txt';out=tmp_path/'normalized.json'
    src.write_text('2026 FOMC Meetings December 8-9')
    assert main(['--source','fed','--input',str(src),'--fetched-ts','100','--output',str(out)])==0
    value=json.loads(out.read_text())
    assert value['events'][0]['fetched_ts']==100
    assert value['events'][0]['forecast'] is None
