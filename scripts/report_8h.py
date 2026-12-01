#!/usr/bin/env python3
"""Gera e GUARDA o relatorio de 8h (texto) em data/reports/. Sem envio, sem rede.

Uso: python scripts/report_8h.py [--db data/omnidayt.db] [--hours 8] [--out-dir data/reports]
Somente leitura no banco. SOMBRA/DEMO.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.reporting import build_period_report  # noqa: E402


def generate(db: str, hours: int, out_dir: str, now: datetime | None = None,
             ops_dir: str | None = None, legado_dir: str | None = None) -> Path:
    now = now or datetime.now(timezone.utc)
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        text = build_period_report(conn, hours=hours, now=now)
    finally:
        conn.close()
    # v22x37zj (decisão registrada): um sqlite por conta. Com o banco REAL
    # irmao (<stem>-real<sufixo>), o relatorio traz uma secao REAL
    # SEPARADA; sem ele o texto DEMO segue byte-identico.
    _p = Path(db)
    _real = _p.with_name(_p.stem + "-real" + _p.suffix)
    if _real.is_file() and not _p.stem.endswith("-real"):
        rconn = sqlite3.connect(f"file:{_real}?mode=ro", uri=True)
        rconn.row_factory = sqlite3.Row
        try:
            rtext = build_period_report(rconn, hours=hours, now=now)
        finally:
            rconn.close()
        text = (text + "\n\n=== CONTA REAL (banco " + _real.name
                + ") ===\n" + rtext)
    # item 5 (decisão registrada): so com --ops-dir; sem ele o texto segue
    # byte-identico. So leitura, so exibicao.
    if ops_dir:
        from engine import reporting_desempenho as _rd
        text = text + "\n\n" + _rd.texto(_rd.resumo(ops_dir, legado_dir))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"relatorio-{now.strftime('%Y%m%d-%H%M')}.txt"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.getenv("OMNIDAYT_DB", "data/omnidayt.db"))
    ap.add_argument("--hours", type=int, default=8)
    ap.add_argument("--out-dir", default="data/reports")
    ap.add_argument("--ops-dir", default=None)
    ap.add_argument("--legado-dir", default=None)
    a = ap.parse_args()
    if not Path(a.db).exists():
        print(f"banco nao encontrado: {a.db}")
        return 2
    print(generate(a.db, a.hours, a.out_dir, None, a.ops_dir, a.legado_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
