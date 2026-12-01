import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from engine.jobs import macro_runtime as mr
from engine.jobs import news_runtime as nr
from engine.ops import durable_json as dj

REPO = Path(__file__).resolve().parents[1]


def mk(tmp_path):
    return nr.NewsRuntime(tmp_path / "n.db", tmp_path / "status.json")


def test_news_report_writes_durably_no_fixed_tmp(tmp_path):
    r = mk(tmp_path)
    r.report()
    assert json.loads((tmp_path / "status.json").read_text())["sources"]
    assert not (tmp_path / "status.tmp").exists()
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(dj.TMP_SUFFIX)]
    r.close()


def test_latch_survives_restart_and_kill_mid_report_keeps_old_latch(tmp_path):
    r = mk(tmp_path)
    sid = next(iter(r.state))
    r.state[sid]["status"] = "latched_HTTP403"
    r.report()
    r.close()
    code = f"""
        import os
        from engine.jobs import news_runtime as nr
        r = nr.NewsRuntime({str(tmp_path / 'n.db')!r}, {str(tmp_path / 'status.json')!r})
        r.state[{sid!r}]['status'] = 'ok_nao_deve_gravar'
        os.replace = lambda a, b: os._exit(9)
        r.report()
    """
    e = dict(os.environ, PYTHONPATH=str(REPO))
    assert subprocess.run([sys.executable, "-c", textwrap.dedent(code)], env=e,
                          cwd=str(REPO), timeout=60).returncode == 9
    r2 = mk(tmp_path)
    assert r2.state[sid]["status"] == "latched_HTTP403"      # latch intacto
    r2.close()


@pytest.mark.parametrize("content", ["", "{", '{"sources": 5}'])
def test_corrupt_or_empty_status_fails_closed(tmp_path, content):
    (tmp_path / "status.json").write_text(content)
    with pytest.raises(ValueError, match="operator review"):
        mk(tmp_path)


def test_unreadable_status_fails_closed(tmp_path, monkeypatch):
    (tmp_path / "status.json").write_text("{}")
    real = Path.read_text

    def bad(self, *a, **k):
        if self.name == "status.json":
            raise PermissionError(13, "x")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", bad)
    with pytest.raises(ValueError, match="operator review"):
        mk(tmp_path)


class FakeResp:
    status_code = 200

    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def aiter_bytes(self):
        yield self.body


class FakeClient:
    def __init__(self, body):
        self.body = body

    def stream(self, *a, **k):
        return FakeResp(self.body)


BODY = json.dumps([{"data": "01/01/2020", "valor": "0.05"}]).encode()


def test_macro_output_durable_and_tmp_suffix_output_edge(tmp_path):
    out = tmp_path / "macro.json"
    asyncio.run(mr.collect(FakeClient(BODY), str(tmp_path / "m.db"), str(out)))
    assert json.loads(out.read_text())["schema"] == "omnidayt.macro_research.v1"
    edge = tmp_path / "saida.tmp"
    asyncio.run(mr.collect(FakeClient(BODY), str(tmp_path / "m.db"), str(edge)))
    assert json.loads(edge.read_text())["items"]
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(dj.TMP_SUFFIX)]
    c = sqlite3.connect(tmp_path / "m.db")
    assert c.execute("select count(*) from macro_research").fetchone()[0] == 1
    c.close()


def test_macro_kill_before_replace_keeps_old_output(tmp_path):
    out = tmp_path / "macro.json"
    out.write_text('{"old": true}')
    code = f"""
        import asyncio, os, json
        from engine.jobs import macro_runtime as mr
        os.replace = lambda a, b: os._exit(9)
        class R:
            status_code = 200
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def aiter_bytes(self):
                yield {BODY!r}
        class C:
            def stream(self, *a, **k): return R()
        asyncio.run(mr.collect(C(), {str(tmp_path / 'm.db')!r}, {str(out)!r}))
    """
    e = dict(os.environ, PYTHONPATH=str(REPO))
    assert subprocess.run([sys.executable, "-c", textwrap.dedent(code)], env=e,
                          cwd=str(REPO), timeout=60).returncode == 9
    assert json.loads(out.read_text()) == {"old": True}
