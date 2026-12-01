"""Testes offline do verificador de fontes (T70). Sem rede."""
import importlib.util
from pathlib import Path

def _load():
    p = Path(__file__).resolve().parents[1] / "scripts" / "check_news_sources.py"
    spec = importlib.util.spec_from_file_location("check_news_sources", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

def test_script_imports_without_network():
    m = _load()
    assert hasattr(m, "main")

def test_filter_never_returns_more_than_input():
    m = _load()
    items = [{"title": "x", "categories": ["macro"]}, {"title": "y"}]
    out = m._filter_news_items(items, "BINARY")
    assert len(out) <= len(items)
