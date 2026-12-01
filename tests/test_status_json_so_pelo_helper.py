"""Trava: todo acesso de LEITURA ao status.json do news runtime passa por
read_text_com_retry (PermissionError transitorio no Windows). Texto, nao runtime."""
from pathlib import Path

ARQS = ["engine/jobs/news_runtime.py", "engine/jobs/rss_recovery.py",
        "scripts/aceite_1_live_demo.py", "scripts/check_news_fresh.py"]
PROIBIDOS = ["self.status_path.read_text(", "status_path.read_text(",
             "Path(status_path).read_text(", "open(status_path, 'r'"]


def test_nenhuma_leitura_direta_do_status():
    for a in ARQS:
        src = Path(a).read_text(encoding="utf-8")
        for p in PROIBIDOS:
            assert p not in src, (a, p)
        assert "read_text_com_retry" in src, a
    rec = Path("engine/jobs/rss_recovery.py").read_text(encoding="utf-8")
    assert "json.loads(path.read_text())" not in rec
