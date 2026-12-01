"""Endpoint leve para reportar a saúde do motor."""
from __future__ import annotations

import time

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse


class HealthReporter:
    def __init__(self, stale_after_s: float = 120.0) -> None:
        self.stale_after_s = stale_after_s
        self.started_at = time.time()
        self.last_activity_at = self.started_at
        self.ws_connected = False
        self.mode = "OBSERVE"

    def touch(self) -> None:
        self.last_activity_at = time.time()

    def set_ws(self, connected: bool) -> None:
        self.ws_connected = connected

    def is_stale(self) -> bool:
        return time.time() - self.last_activity_at > self.stale_after_s


def build_app(reporter: HealthReporter) -> FastAPI:
    app = FastAPI()

    @app.get("/health")
    def health():
        now = time.time()
        payload = {
            "status": "stale" if reporter.is_stale() or not reporter.ws_connected else "ok",
            "uptime_s": int(now - reporter.started_at),
            "ws_connected": reporter.ws_connected,
            "mode": reporter.mode,
            "last_activity_age_s": max(0.0, now - reporter.last_activity_at),
        }
        if payload["status"] == "stale":
            from fastapi.responses import JSONResponse
            return JSONResponse(status_code=503, content=payload)
        return payload

    @app.get("/", response_class=PlainTextResponse)
    def root() -> str:
        return "OmniDayT ok"

    return app
