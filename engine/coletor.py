"""Entrypoint do coletor contínuo (a): python -m engine.coletor --data-dir PASTA

Fiação REAL: engine.launcher.__main__.main(work=collector_work). NÃO é o
launcher ocioso: o work injetado é o coletor contínuo com parada limpa.

Escopo PÚBLICO, declarado e FORÇADO neste processo antes de qualquer import
do engine (ambiente hostil NÃO vence — nada de setdefault, e o cache de
Settings é limpo depois do reforço):
- DERIV_API_TOKEN esvaziado SEMPRE (sem authorize; só ticks públicos).
- DERIV_SYMBOLS = R_100 SEMPRE (1 símbolo sintético público).
- DATABASE_PATH = <data-dir>/coletor.db (absoluto, contido no data-dir).
- ODT_HOME = pai do data-dir (logs do odt_logger sob a raiz).
  Staging: --data-dir "%ODT_HOME%\\data" → db em data\\, logs em logs\\.

DEMO apenas: o Launcher passa pelo demo_guard (environment=real bloqueia).
Nenhuma ordem, nenhuma conta, nenhum envio. Bandeja: engine.launcher.
win_tray.Tray no Windows (via __main__); fora do Windows o __main__ recusa
sem tray_factory (rc 3) — coletor contínuo é frente Windows.
"""
from __future__ import annotations

import argparse
import os


def forcar_escopo_publico(data_dir: str) -> None:
    """Escopo público FORÇADO: env hostil ou .env NÃO vencem estes valores."""
    os.environ["DERIV_API_TOKEN"] = ""  # público: sem token, sem authorize
    os.environ["DERIV_WS_URL"] = "wss://api.derivws.com/trading/v1/options/ws/public"
    os.environ["DERIV_SYMBOLS"] = "R_100"  # 1 símbolo sintético, SEMPRE
    os.environ["DATABASE_PATH"] = os.path.join(data_dir, "coletor.db")
    os.environ["ODT_HOME"] = os.path.dirname(data_dir)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="Omni Day Trade coletor")
    p.add_argument("--data-dir", required=True)
    a, _unknown = p.parse_known_args(argv)

    data = os.path.abspath(a.data_dir)
    forcar_escopo_publico(data)

    from engine.collector_work import collector_work
    from engine.config import get_settings
    get_settings.cache_clear()  # Settings cacheado/.env NÃO vence o escopo
    from engine.launcher.__main__ import main as launcher_main
    return launcher_main(argv, work=collector_work)


if __name__ == "__main__":
    raise SystemExit(main())
