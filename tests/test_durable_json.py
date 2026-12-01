import asyncio
import json
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

from engine.ops import durable_json as dj

REPO = Path(__file__).resolve().parents[1]


def child(body):
    e = dict(os.environ, PYTHONPATH=str(REPO))
    return subprocess.run([sys.executable, "-c", textwrap.dedent(body)], env=e,
                          cwd=str(REPO), timeout=60)


def test_write_roundtrip_overwrite_and_no_tmp_left(tmp_path):
    p = tmp_path / "s.json"
    dj.write_text_durable(p, '{"a":1}')
    dj.write_text_durable(p, '{"a":2}')
    assert json.loads(p.read_text()) == {"a": 2}
    assert not [x for x in tmp_path.iterdir() if x.name.endswith(dj.TMP_SUFFIX)]
    assert oct(p.stat().st_mode & 0o777) == "0o600"


def test_output_name_ending_in_tmp_works(tmp_path):
    p = tmp_path / "saida.tmp"
    dj.write_text_durable(p, "x")
    dj.write_text_durable(p, "y")
    assert p.read_text() == "y"


def test_kill_before_replace_keeps_old_and_next_write_cleans_exact_name_only(tmp_path):
    p = tmp_path / "s.json"
    dj.write_text_durable(p, '{"v":"old"}')
    child(f"""
        import os
        from engine.ops import durable_json as dj
        os.replace = lambda a, b: os._exit(9)
        dj.write_text_durable({str(p)!r}, '{{"v":"new"}}')
    """)
    assert json.loads(p.read_text()) == {"v": "old"}
    orphans = [x.name for x in tmp_path.iterdir() if x.name.endswith(dj.TMP_SUFFIX)]
    assert len(orphans) == 1
    (tmp_path / ".s.json.terceiro.djtmp").write_text("t")          # nome fora do padrão
    (tmp_path / ".outro.json.aaaaaaaaaaaa.djtmp").write_text("t")   # outro destino
    dj.write_text_durable(p, '{"v":"new"}')
    names = {x.name for x in tmp_path.iterdir()}
    assert orphans[0] not in names
    assert ".s.json.terceiro.djtmp" in names and ".outro.json.aaaaaaaaaaaa.djtmp" in names
    assert json.loads(p.read_text()) == {"v": "new"}


def test_kill_after_replace_new_content_visible(tmp_path):
    p = tmp_path / "s.json"
    child(f"""
        import os
        from engine.ops import durable_json as dj
        dj._sync_dir = lambda d: os._exit(8)
        dj.write_text_durable({str(p)!r}, '{{"v":"new"}}')
    """)
    assert json.loads(p.read_text()) == {"v": "new"}


def test_dir_sync_failure_raises_durability_unknown_but_content_in_place(tmp_path, monkeypatch):
    p = tmp_path / "s.json"
    monkeypatch.setattr(dj, "_sync_dir", lambda d: (_ for _ in ()).throw(OSError(5, "io")))
    with pytest.raises(dj.DurabilityUnknown):
        dj.write_text_durable(p, "ok")
    assert p.read_text() == "ok"


def test_write_failure_before_replace_keeps_old_and_removes_tmp(tmp_path, monkeypatch):
    p = tmp_path / "s.json"
    dj.write_text_durable(p, "old")
    monkeypatch.setattr(dj.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError(28, "full")))
    with pytest.raises(OSError):
        dj.write_text_durable(p, "new")
    monkeypatch.undo()
    assert p.read_text() == "old"
    assert not [x for x in tmp_path.iterdir() if x.name.endswith(dj.TMP_SUFFIX)]


def test_concurrent_writers_never_expose_partial_file(tmp_path):
    p = tmp_path / "s.json"
    dj.write_text_durable(p, json.dumps({"n": 0}))
    stop = []

    def w(k):
        for i in range(40):
            dj.write_text_durable(p, json.dumps({"n": k * 1000 + i, "pad": "x" * 5000}))

    seen_bad = []

    def r():
        while not stop:
            try:
                json.loads(p.read_text())
            except ValueError:
                seen_bad.append(1)

    th = [threading.Thread(target=w, args=(k,)) for k in (1, 2)]
    rt = threading.Thread(target=r)
    rt.start()
    [t.start() for t in th]
    [t.join() for t in th]
    stop.append(1)
    rt.join()
    assert not seen_bad
    assert not [x for x in tmp_path.iterdir() if x.name.endswith(dj.TMP_SUFFIX)]
