from datetime import datetime,timezone
import pytest
from engine.data.dtrader_capture import audit_capture,normalize_capture
DATA=b'Date,Time,Open,High,Low,Close\n2026-11-07,15:58,10,12,9,11\n2026-11-07,15:59,11,12,10,11.5\n2026-11-07,16:00,11,12,10,11.5\n2026-11-07,16:00,11,13,10,12.5\n'
NOW=datetime(2026,11,7,21,tzinfo=timezone.utc)


def test_audit_excludes_every_latest_mutating_candle_without_market_guess():
    report,rows=audit_capture(DATA)
    assert report['rows']==4 and report['candidate_closed_rows']==2
    assert report['excluded_final_rows']==2 and report['timezone']=='missing'
    assert report['market_identity']=='missing' and report['distinct_intervals_s']==[60]


def test_normalization_needs_all_load_bearing_fields():
    with pytest.raises(ValueError):normalize_capture(DATA,symbol='R_100',asset_class='synthetic_index',timezone='UTC',as_of=NOW)
    result=normalize_capture(DATA,symbol='R_100',asset_class='synthetic_index',timezone='UTC',as_of=NOW,bar_open_confirmed=True)
    assert result['closed_count']==2 and result['excluded_final_snapshot_rows']==2
    assert not result['source_verified'] and result['original_source_sha256']


def test_old_duplicate_cannot_be_silently_deduplicated():
    bad=DATA.replace(b'2026-11-07,15:59',b'2026-11-07,15:58')
    with pytest.raises(ValueError):audit_capture(bad)
