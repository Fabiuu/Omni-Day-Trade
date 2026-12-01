from dataclasses import replace
from datetime import datetime,timezone
import pytest
from engine.data.history_normalization import HistorySchema,normalize_csv
NOW=datetime.fromtimestamp(1800,timezone.utc)
SCHEMA=HistorySchema('R_100','synthetic_index',60,
                     {'timestamp':'time','open':'o','high':'h','low':'l','close':'c'},'epoch_s')
DATA=b'time,o,h,l,c\n1200,10,12,9,11\n1260,11,12,10,11.5\n1740,11,12,10,11.5\n1800,11,12,10,11.5\n'


def test_explicit_schema_closes_bars_and_reports_gaps_without_calibration():
    out=normalize_csv(DATA,SCHEMA,as_of=NOW,source_ref='local:fixture.csv')
    assert out['closed_count']==3 and out['excluded_open_count']==1
    assert out['gaps']==[(1260,1740)]
    assert not out['source_verified'] and not out['calibrated']
    assert out['outcome_kind']=='ohlc_proxy_not_demo_contract'


@pytest.mark.parametrize('data',[DATA.replace(b'1260',b'1200'),DATA.replace(b'1740',b'1860'),
                                 DATA.replace(b',10,12,9,11',b',0,12,9,11'),
                                 DATA.replace(b',10,12,9,11',b',10,8,9,11'),
                                 b'time,time,o,h,l,c\n1200,1200,10,12,9,11\n'])
def test_invalid_captures_fail_closed(data):
    with pytest.raises(ValueError):normalize_csv(data,SCHEMA,as_of=NOW,source_ref='local:fixture.csv')


def test_naive_timestamp_never_assumes_local_timezone():
    data=b'time,o,h,l,c\n1970-01-01T00:20:00,10,12,9,11\n'
    schema=replace(SCHEMA,timestamp_format='iso8601')
    with pytest.raises(ValueError):normalize_csv(data,schema,as_of=NOW,source_ref='local:fixture.csv')
    assert normalize_csv(data,replace(schema,timezone='UTC'),as_of=NOW,source_ref='local:fixture.csv')['first_epoch']==1200


def test_ambiguous_dst_needs_timestamp_offset():
    data=b'time,o,h,l,c\n2026-11-01T01:30:00,10,12,9,11\n'
    schema=replace(SCHEMA,timestamp_format='iso8601',timezone='America/New_York')
    with pytest.raises(ValueError):normalize_csv(data,schema,as_of=datetime(2026,11,7,tzinfo=timezone.utc),source_ref='local:fixture.csv')


def test_forex_explicit_identity_and_decimal_separator():
    data=b'time;o;h;l;c\n1200000;10,0;12,0;9,0;11,0\n'
    schema=replace(SCHEMA,symbol='EURUSD',asset_class='forex',timestamp_format='epoch_ms',delimiter=';',decimal_mark=',')
    out=normalize_csv(data,schema,as_of=NOW,source_ref='local:fixture.csv')
    assert out['symbol']=='EURUSD' and out['candles'][0]['epoch']==1200
