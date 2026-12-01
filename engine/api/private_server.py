"""Private dashboard entry point. Importing never starts the engine or collector."""
from __future__ import annotations

import hmac
import os
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from engine.api.main import app as dashboard

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


def create_private_app(*, token: str = "") -> FastAPI:
    app = FastAPI(title="OmniDayT private dashboard", docs_url=None, redoc_url=None,
                  openapi_url=None)

    @app.middleware("http")
    async def require_access(request: Request, call_next):
        host = request.client.host if request.client else ""
        if token:
            supplied = request.headers.get("authorization", "")
            if not hmac.compare_digest(supplied, "Bearer " + token):
                return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        elif host not in LOCAL_HOSTS:
            return JSONResponse({"detail": "Local access only"}, status_code=403)
        return await call_next(request)

    app.mount("/", dashboard)
    return app


def main() -> None:
    import uvicorn
    host = os.environ.get("OMNIDAYT_API_HOST", "127.0.0.1")
    token = os.environ.get("OMNIDAYT_API_TOKEN", "")
    if host not in LOCAL_HOSTS:
        raise RuntimeError("Remote dashboard disabled until HTTPS/private network deployment is verified")
    if token and len(token) < 32:
        raise RuntimeError("API token must have at least 32 characters")
    uvicorn.run(create_private_app(token=token), host=host,
                port=int(os.environ.get("OMNIDAYT_API_PORT", "8001")),
                proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
