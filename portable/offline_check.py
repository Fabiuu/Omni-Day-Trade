"""Offline portable-folder check. No WebSocket connection or account access."""
from __future__ import annotations
from contextlib import closing
import csv
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from engine.models import Candle
from engine.relay import public_capture as capture


def run(*, backend=None):
    original_collect, original_root = capture._collect_candles_raw, capture.DATA_ROOT
    async def synthetic(config):
        # SYNTHETIC, never mixed with actual market capture files.
        candles = [Candle(symbol='R_100',granularity_s=60,epoch=1800000000+i*60,
                          open=100.,high=101.,low=99.,close=100.5) for i in range(3)]
        return candles,capture.Provenance(requested_symbol='R_100',requested_count=3,received_count=3)
    try:
        with tempfile.TemporaryDirectory(prefix='Omni teste com espacos ') as folder:
            capture.DATA_ROOT=Path(folder)/'data'/'readonly_deriv'
            capture._collect_candles_raw=synthetic
            candles,prov=capture.run_public_capture(count=3,data_root=capture.DATA_ROOT,backend=backend)
            base=capture.DATA_ROOT/'candles_R_100_60s'
            # sqlite3.Connection context manager commits/rolls back, but does not close.
            # Close before TemporaryDirectory cleanup, which requires this on Windows.
            with closing(sqlite3.connect(str(base)+'.db')) as conn:
                assert conn.execute('SELECT COUNT(*) FROM candles').fetchone()[0]==3
            with Path(str(base)+'.csv').open(newline='',encoding='utf-8') as stream:
                assert len(list(csv.DictReader(stream)))==3
            assert json.loads(Path(str(base)+'.provenance.json').read_text())['read_only'] is True
            assert len(candles)==3
    finally:
        capture._collect_candles_raw, capture.DATA_ROOT=original_collect, original_root
    print('OK: teste offline sintético, SQLite/CSV/JSON, pasta com espaços e guarda inicial.')
    print('Sem rede. Não comprova acesso Deriv nem uso prolongado de CPU/RAM.')


if __name__=='__main__':
    try:
        run()
    except Exception as exc:
        print(f'FALHA no diagnóstico offline: {exc}')
        raise SystemExit(1)
