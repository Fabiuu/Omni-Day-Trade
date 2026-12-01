import sqlite3
from datetime import datetime, timezone

from engine.storage.db import SCHEMA_PATH
from scripts.report_8h import generate


def test_generate_stores_text_without_sending(tmp_path):
    db = tmp_path / "t.db"
    c = sqlite3.connect(db)
    c.executescript(SCHEMA_PATH.read_text())
    c.commit()
    c.close()
    p = generate(str(db), 8, str(tmp_path / "rep"), now=datetime(2026, 11, 7, 11, 0, tzinfo=timezone.utc))
    assert p.name == "relatorio-20261107-1100.txt"
    txt = p.read_text(encoding="utf-8")
    assert "SOMBRA/DEMO" in txt and "sem dados" in txt
    assert not list((tmp_path / "rep").glob("*.tmp"))
