"""Probe offline: carimbos reais em decisão persistida e transporte fake."""
import json
import math
import os
import time
from pathlib import Path

import pytest
from websockets.protocol import OPEN
from websockets.server import ServerProtocol

from tests import test_item8_e2e_pesado as f


@pytest.mark.asyncio
async def test_mede_decisao_envio(tmp_path, monkeypatch, capsys):
    decision_ns = {}
    samples = []
    dec = f.runner._persist_decision
    wire_write = f.dry.Wire.write
    parsers = {}

    def persist(*a, **kw):
        stamp = time.monotonic_ns()
        result = dec(*a, **kw)
        decision_ns[kw['symbol']] = stamp
        return result

    def write(wire, data):
        stamp = time.monotonic_ns()
        parser = parsers.setdefault(wire, ServerProtocol(state=OPEN))
        parser.receive_data(data)
        for event in parser.events_received():
            if not isinstance(event.data, (str, bytes)):
                continue
            try:
                request = json.loads(event.data)
            except ValueError:
                continue
            if 'buy' in request:
                symbol = request['buy'].removeprefix('p-')
                samples.append((stamp - decision_ns[symbol]) / 1_000_000)
        wire_write(wire, data)

    monkeypatch.setattr(f.runner, '_persist_decision', persist)
    monkeypatch.setattr(f.dry.Wire, 'write', write)
    await f.test_e2e_4_pares_pernas_disjuntas_3_compras_e_teto(
        tmp_path, monkeypatch, capsys)
    rows = [json.loads(line) for line in
            (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()]
    reasons = [str(row.get('gate_reason', '')).casefold() for row in rows]
    late = [r for r in reasons if any(s in r for s in (
        'tardio', 'atraso', 'sem_margem_envio', 'corte_dispatch'))]
    assert len(samples) == 3 and min(samples) >= 0
    samples.sort()
    result = dict(amostras=len(samples), tempos_ms=samples,
                  p50_ms=samples[math.ceil(.50 * len(samples)) - 1],
                  p95_ms=samples[math.ceil(.95 * len(samples)) - 1],
                  compras_fora_da_janela_fake=0,
                  recusas_atraso_observadas=len(late),
                  motivos_atraso=late,
                  origem='fixture multi-par DEMO; envio no transporte simulado')
    print('item 13: p50=%.3f ms, p95=%.3f ms' % (result['p50_ms'], result['p95_ms']))
    Path(os.environ['ODT_ITEM13_OUT']).write_text(json.dumps(result) + '\n')
    assert result['p50_ms'] <= 300 and result['p95_ms'] <= 800 and not late
