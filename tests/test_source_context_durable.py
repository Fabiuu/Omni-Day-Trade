import asyncio
import json
import os
import subprocess
import sys
import textwrap
import types
from dataclasses import dataclass
from pathlib import Path

import pytest

from engine.ops import durable_json as dj

REPO = Path(__file__).resolve().parents[1]
STUBS = """
import sys, types
from dataclasses import dataclass
@dataclass
class Vote:
    approve: bool = False
class NewsAnalyst:
    async def analyze(self, a, ctx):
        return Vote()
class LocalSourceContext:
    def __init__(self, db, asset_class=None): pass
    def recent_items(self, now, window_s=None, limit=20): return []
def assemble_evidence(items, **k): return {"accepted": []}
def news_evidence(item, **k): return {}
for name, attrs in {
    "engine.agents": {}, "engine.agents.analysts": {"NewsAnalyst": NewsAnalyst},
    "engine.data": {}, "engine.data.local_source_context": {"LocalSourceContext": LocalSourceContext},
    "engine.data.evidence_contract": {"assemble_evidence": assemble_evidence, "news_evidence": news_evidence},
}.items():
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules.setdefault(name, m)
"""


def load():
    try:
        from engine.jobs import source_context_cycle as m
        return m
    except ImportError:
        exec(STUBS, {})
        from engine.jobs import source_context_cycle as m
        return m


def _mkdb(tmp_path):
    """DB real vazio (schema do NewsRuntime): com os módulos reais, a leitura
    ro exige o arquivo; sem isso o teste só passava com stubs."""
    from engine.jobs.news_runtime import NewsRuntime
    db = tmp_path / "n.db"
    NewsRuntime(db, tmp_path / "st.json").close()
    return str(db)


def test_output_durable_valid_json_no_fixed_tmp(tmp_path):
    m = load()
    out = tmp_path / "ctx.json"
    p = asyncio.run(m.consume_source_context(_mkdb(tmp_path), str(out), now_epoch=1700000000))
    on_disk = json.loads(out.read_text())
    assert on_disk["digest"] == p["digest"] and on_disk["schema"] == "omnidayt.source_context.v1"
    assert not (tmp_path / "ctx.tmp").exists()
    assert not [x for x in tmp_path.iterdir() if x.name.endswith(dj.TMP_SUFFIX)]


def test_kill_before_replace_keeps_previous_output(tmp_path):
    out = tmp_path / "ctx.json"
    out.write_text('{"old": true}')
    code = f"""
        import os, sys, asyncio
        sys.path.insert(0, {str(REPO / 'tests')!r})
        from test_source_context_durable import load
        m = load()
        os.replace = lambda a, b: os._exit(9)
        asyncio.run(m.consume_source_context({_mkdb(tmp_path)!r}, {str(out)!r}, now_epoch=1700000000))
    """
    e = dict(os.environ, PYTHONPATH=str(REPO))
    rc = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], env=e,
                        cwd=str(REPO), timeout=60).returncode
    assert rc == 9 and json.loads(out.read_text()) == {"old": True}


def test_output_ending_in_tmp_works(tmp_path):
    m = load()
    out = tmp_path / "ctx.tmp"
    asyncio.run(m.consume_source_context(_mkdb(tmp_path), str(out), now_epoch=1700000000))
    assert json.loads(out.read_text())["generated_at"] == 1700000000


def _items_ctx(monkeypatch, m, items, seen=None):
    """LocalSourceContext falso com itens controlados; evidence aceita tudo.
    seen (opcional): lista que recebe os contextos entregues ao NewsAnalyst."""
    class FakeLSC:
        def __init__(self, db, asset_class=None): pass
        def recent_items(self, now, window_s=None, limit=20): return list(items)
    monkeypatch.setattr(m, "LocalSourceContext", FakeLSC)
    if seen is not None:
        from dataclasses import dataclass
        @dataclass
        class V:
            approve: bool = False
        class RecAnalyst:
            async def analyze(self, a, ctx):
                seen.append(ctx)
                return V()
        monkeypatch.setattr(m, "NewsAnalyst", RecAnalyst)
    monkeypatch.setattr(m, "assemble_evidence",
                        lambda ev, **k: {"accepted": [{"source": i["source"], "source_ref": i["link"]}
                                                      for i in items]})
    monkeypatch.setattr(m, "news_evidence", lambda item, **k: {})


def test_news_oneline_present_empty_when_no_items(tmp_path):
    """Sem itens coletados, news_oneline existe e é string vazia (aditivo)."""
    m = load()
    out = tmp_path / "ctx.json"
    p = asyncio.run(m.consume_source_context(_mkdb(tmp_path), str(out), now_epoch=1700000000))
    for ctx in p["contexts"]:
        assert ctx["news_oneline"] == ""
    on_disk = json.loads(out.read_text())
    assert all("news_oneline" in c for c in on_disk["contexts"])


def test_news_oneline_formats_collector_items(tmp_path, monkeypatch):
    """Itens dos coletores viram UMA linha com timestamp UTC (ideia 2)."""
    m = load()
    items = [{"source": "gdelt", "link": "https://x/1", "title": "  Fed   holds\nrates ",
              "published_epoch": 1700000000},
             {"source": "federal_reserve", "link": "https://x/2", "title": "B title",
              "published_epoch": 1700000060}]
    seen = []
    _items_ctx(monkeypatch, m, items, seen)
    out = tmp_path / "ctx.json"
    p = asyncio.run(m.consume_source_context(_mkdb(tmp_path), str(out), now_epoch=1700000100))
    for ctx in p["contexts"]:
        lines = ctx["news_oneline"].split("\n")
        assert lines == ["[2023-11-14 22:13 UTC] Fed holds rates (gdelt)",
                         "[2023-11-14 22:14 UTC] B title (federal_reserve)"]
    # contexto do analista: news_oneline novo + news_summary legado intacto
    assert len(seen) == 1
    for actx in seen:
        assert actx["news_oneline"].startswith("[2023-11-14 22:13 UTC]")
        assert actx["news_summary"] == "  Fed   holds\nrates ; B title"


def test_news_oneline_skips_invalid_items(tmp_path, monkeypatch):
    """Itens sem título/epoch válidos são pulados na linha, sem derrubar o ciclo."""
    m = load()
    items = [{"source": "gdelt", "link": "https://x/1", "title": "", "published_epoch": 1700000000},
             {"source": "gdelt", "link": "https://x/2", "title": "ok", "published_epoch": 10**100},
             {"source": "gdelt", "link": "https://x/3", "title": "ok2", "published_epoch": True},
             {"source": "gdelt", "link": "https://x/4", "title": "válido", "published_epoch": 1700000000}]
    _items_ctx(monkeypatch, m, items)
    out = tmp_path / "ctx.json"
    p = asyncio.run(m.consume_source_context(_mkdb(tmp_path), str(out), now_epoch=1700000100))
    for ctx in p["contexts"]:
        assert ctx["news_oneline"] == "[2023-11-14 22:13 UTC] válido (gdelt)"


def test_news_oneline_deterministic_digest(tmp_path, monkeypatch):
    """Mesmos itens -> mesmo news_oneline e mesmo digest do payload."""
    m = load()
    items = [{"source": "gdelt", "link": "https://x/1", "title": "t", "published_epoch": 1700000000}]
    _items_ctx(monkeypatch, m, items)
    p1 = asyncio.run(m.consume_source_context(_mkdb(tmp_path), str(tmp_path / "a.json"), now_epoch=1700000100))
    p2 = asyncio.run(m.consume_source_context(_mkdb(tmp_path), str(tmp_path / "b.json"), now_epoch=1700000100))
    assert p1["digest"] == p2["digest"]
    assert p1["contexts"][0]["news_oneline"] == p2["contexts"][0]["news_oneline"]
