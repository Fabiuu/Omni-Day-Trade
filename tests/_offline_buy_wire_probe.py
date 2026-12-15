"""Test-only timestamp hook for the actual BUY framing path."""
import time

from websockets.protocol import Protocol


def install_buy_frame_probe(monkeypatch, record, *, now_ns=time.perf_counter_ns):
    original = Protocol.send_text

    def send_text(protocol, payload, *args, **kwargs):
        if isinstance(payload, bytes) and b'"buy":' in payload:
            record(now_ns())
        return original(protocol, payload, *args, **kwargs)

    monkeypatch.setattr(Protocol, 'send_text', send_text)
