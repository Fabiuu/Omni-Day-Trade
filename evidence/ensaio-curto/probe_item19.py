"""Exporta a mesma serialização canônica coberta pela fixture golden."""
import hashlib
import json
import os
from pathlib import Path

import pytest
import test_golden_borda_off_byte_a_byte as fixture


@pytest.mark.asyncio
async def test_exporta_canonico(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1700000000')
    monkeypatch.setenv('ODT_ITEM6_PAYOUT_CONF', '0')
    out = await fixture._dirige_borda_fixture(tmp_path, monkeypatch, capsys)
    digest, partes = fixture._digest_run(tmp_path, out)
    canon = json.dumps(partes, sort_keys=True, default=str).encode()
    dest = Path(os.environ['ODT_ITEM19_OUT'])
    dest.write_bytes(canon)
    assert hashlib.sha256(dest.read_bytes()).hexdigest() == digest == fixture.DIGEST_ESPERADO
