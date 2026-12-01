import json
import sqlite3

import pytest

from engine.api import main
from engine.storage.db import SCHEMA_PATH


@pytest.fixture
def db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    monkeypatch.setattr(main, "_db", lambda: conn)
    yield conn
    conn.close()


def _j(db, kind, payload):
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,?,?)", (kind, json.dumps(payload)))
    db.commit()


def test_empty_returns_explicit_empty(db):
    assert main.shadow_structure("R_100")["message"]
    assert main.shadow_confidence()["entries"] == []
    val = main.shadow_validation()
    assert val["binary"]["calibrated"] is False and "crypto" not in val


def test_structure_latest_per_symbol(db):
    _j(db, "dl_structure", {"symbol": "R_100", "epoch": 1, "pivots_count": 1, "fvgs_count": 0, "breaks_count": 0, "dashboard": []})
    _j(db, "dl_structure", {"symbol": "R_100", "epoch": 2, "pivots_count": 3, "fvgs_count": 2, "breaks_count": 1, "dashboard": [{"k": 1}]})
    _j(db, "dl_structure", {"symbol": "XYZ1", "epoch": 9, "pivots_count": 7, "fvgs_count": 0, "breaks_count": 0, "dashboard": []})
    out = main.shadow_structure("R_100")
    assert out["epoch"] == 2 and out["pivots_count"] == 3 and out["dashboard"] == [{"k": 1}]


def test_confidence_separated_by_domain_and_read_only(db):
    _j(db, "dl_confidence", {"decision_id": 1, "score": 70, "componentes": {}, "razoes": [], "domain": "binary", "calibrated": False})
    _j(db, "dl_confidence", {"decision_id": 2, "score": 55, "componentes": {}, "razoes": [], "domain": "crypto", "calibrated": False})
    before = db.execute("SELECT COUNT(*) FROM journal").fetchone()[0]
    b = main.shadow_confidence("binary")["entries"]
    c = main.shadow_confidence("crypto")["entries"]
    main.shadow_validation()
    assert [e["score"] for e in b] == [70] and [e["score"] for e in c] == [55]
    assert db.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == before
