import csv
import sqlite3
from datetime import datetime, timezone, timedelta

import pytest

from engine.data.candle_import import CandleImportError, load_candle_csv, load_candle_sqlite

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
HEADER = "symbol,granularity_s,epoch,open,high,low,close\n"


def csvfile(tmp_path, body):
    p = tmp_path / "candles.csv"
    p.write_text(HEADER + body, encoding="utf-8")
    return p


def test_csv_closed_boundary_gaps_and_hash(tmp_path):
    p = csvfile(tmp_path, "R_100,60,1767225540,1,2,0.5,1.5\nR_100,60,1767225660,1,2,0.5,1.5\nR_100,60,1767225720,1,2,0.5,1.5\n")
    # as_of at 1767225780 closes the last candle exactly.
    d = load_candle_csv(p, as_of=datetime.fromtimestamp(1767225780, timezone.utc))
    assert len(d.candles) == 3 and d.excluded_open_count == 0
    assert d.gaps == ((1767225540, 1767225660),)
    assert d.provenance["source_verified"] is False


def test_open_boundary_and_offset_same_instant(tmp_path):
    p = csvfile(tmp_path, "R_100,60,1767225540,1,2,0.5,1.5\nR_100,60,1767225600,1,2,0.5,1.5\n")
    d = load_candle_csv(p, as_of=datetime.fromtimestamp(1767225600, timezone.utc))
    assert len(d.candles) == 1 and d.excluded_open_count == 1
    assert load_candle_csv(p, as_of=datetime(2026, 1, 1, 3, 0, tzinfo=timezone(timedelta(hours=3)))).candles == d.candles


@pytest.mark.parametrize("body", [
    "R_100,60,1767225540,1,2,0.5,1\nR_100,60,1767225540,1,2,0.5,1\n",
    "R_100,60,1767225600,1,2,0.5,1\nR_100,60,1767225540,1,2,0.5,1\n",
    "R_100,60,1767225540,1,NaN,0.5,1\n",
    "R_100,60,1767225540,1,0.5,0.7,1\n",
    "R_100,60,1767225540,1,2,0.5,1\nR_75,60,1767225600,1,2,0.5,1\n",
    "1,60,1767225540,1,2,0.5,1\n",
])
def test_invalid_csv_rejected(tmp_path, body):
    with pytest.raises(CandleImportError):
        load_candle_csv(csvfile(tmp_path, body), as_of=NOW + timedelta(days=1))


def test_timezone_required_future_and_schema(tmp_path):
    p = csvfile(tmp_path, "R_100,60,1767225540,1,2,0.5,1\n")
    with pytest.raises(CandleImportError):
        load_candle_csv(p, as_of=datetime(2026, 1, 1))
    with pytest.raises(CandleImportError):
        load_candle_csv(p, as_of=datetime(2025, 1, 1, tzinfo=timezone.utc))
    p.write_text("symbol,epoch,granularity_s,open,high,low,close\n", encoding="utf8")
    with pytest.raises(CandleImportError):
        load_candle_csv(p, as_of=NOW)


def test_sqlite_read_only_and_no_initialization(tmp_path):
    p = tmp_path / "empty.db"
    with sqlite3.connect(p) as db:
        db.execute("CREATE TABLE candles(symbol,granularity_s,epoch,open,high,low,close)")
    before = p.read_bytes()
    with pytest.raises(CandleImportError):
        load_candle_sqlite(p, as_of=NOW)
    assert p.read_bytes() == before
    q = tmp_path / "data.db"
    with sqlite3.connect(q) as db:
        db.execute("CREATE TABLE candles(symbol,granularity_s,epoch,open,high,low,close)")
        db.execute("INSERT INTO candles VALUES('R_100',60,1767225540,1,2,.5,1)")
    assert len(load_candle_sqlite(q, as_of=datetime.fromtimestamp(1767225600, timezone.utc)).candles) == 1


def test_symlink_and_sidecar_guard(tmp_path):
    p = csvfile(tmp_path, "R_100,60,1767225540,1,2,0.5,1\n")
    link = tmp_path / "link.csv"
    link.symlink_to(p)
    with pytest.raises(CandleImportError):
        load_candle_csv(link, as_of=NOW)
    side = tmp_path / "meta.json"
    side.write_text('{"read_only":false}', encoding="utf8")
    with pytest.raises(CandleImportError):
        load_candle_csv(p, as_of=NOW, provenance_path=side)

from pathlib import Path


@pytest.mark.parametrize('field,value', [(1, '9'*5000), (2, '9'*5000), (2, '1e9'), (3,'1e1000'), (3,' 1'), (3,'1_000')])
def test_review_extreme_csv_rejected(tmp_path, field, value):
    row=['R_100','60','1767225540','1','2','.5','1']
    row[field]=value
    with pytest.raises(CandleImportError):
        load_candle_csv(csvfile(tmp_path, ','.join(row)+'\n'), as_of=NOW)


def test_review_sqlite_text_epoch_rejected(tmp_path):
    p=tmp_path/'text.db'
    with sqlite3.connect(p) as con:
        con.execute('CREATE TABLE candles(symbol,granularity_s,epoch,open,high,low,close)')
        con.execute("INSERT INTO candles VALUES('R_100',60,'1767225540',1,2,.5,1)")
    before=p.read_bytes()
    with pytest.raises(CandleImportError):
        load_candle_sqlite(p, as_of=NOW)
    assert p.read_bytes()==before


def test_review_sqlite_wal_rejected_without_touching_source(tmp_path):
    p=tmp_path/'wal.db'
    with sqlite3.connect(p) as con:
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('CREATE TABLE candles(symbol,granularity_s,epoch,open,high,low,close)')
        con.execute("INSERT INTO candles VALUES('R_100',60,1767225540,1,2,.5,1)")
        con.commit()
        before=p.read_bytes()
        wal=Path(str(p)+'-wal').read_bytes()
        with pytest.raises(CandleImportError):
            load_candle_sqlite(p, as_of=NOW)
        assert p.read_bytes()==before and Path(str(p)+'-wal').read_bytes()==wal


def test_review_parent_symlink_rejected(tmp_path):
    real=tmp_path/'real'; real.mkdir()
    p=csvfile(real,'R_100,60,1767225540,1,2,.5,1\n')
    link=tmp_path/'dir-link'; link.symlink_to(real,target_is_directory=True)
    with pytest.raises(CandleImportError):
        load_candle_csv(link/p.name,as_of=NOW)


def test_review_sidecar_whitelist_and_identity(tmp_path):
    import json
    p=csvfile(tmp_path,'R_100,60,1767225540,1,2,.5,1\n')
    obj=dict(source='wss://ws.derivws.com/websockets/v3',method='ticks_history',requested_symbol='R_100',requested_granularity_s=60,received_count=1,received_first_epoch=1767225540,received_last_epoch=1767225540,collection_utc_ms=1767225600000,guard_status='ok',read_only=True,untrusted_note='must not propagate')
    side=tmp_path/'meta.json'; side.write_text(json.dumps(obj))
    d=load_candle_csv(p,as_of=NOW,provenance_path=side)
    assert 'untrusted_note' not in d.provenance
    obj['requested_symbol']='R_75'; side.write_text(json.dumps(obj))
    with pytest.raises(CandleImportError):
        load_candle_csv(p,as_of=NOW,provenance_path=side)


def test_review_bounded_row_fetch(tmp_path,monkeypatch):
    import engine.data.candle_import as ci
    p=tmp_path/'limit.db'
    with sqlite3.connect(p) as con:
        con.execute('CREATE TABLE candles(symbol,granularity_s,epoch,open,high,low,close)')
        con.executemany("INSERT INTO candles VALUES('R_100',60,?,1,2,.5,1)",[(1767225420,),(1767225480,),(1767225540,)])
    monkeypatch.setattr(ci,'MAX_ROWS',2)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(p,as_of=NOW)
