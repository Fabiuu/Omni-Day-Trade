"""One-shot current public endpoint diagnostic. Never invoked at import.

Separate from the legacy trading client. No auth, requests, subscriptions,
retries or fallback endpoints. The caller must obtain approval before execution.
"""
import asyncio
from datetime import datetime, timezone
import time

PUBLIC_OPTIONS_WS = 'wss://api.derivws.com/trading/v1/options/ws/public'


async def diagnose_public_handshake(*, connector=None):
    if connector is None:
        from websockets.asyncio.client import connect
        connector = connect
    started = time.monotonic()
    result = dict(endpoint=PUBLIC_OPTIONS_WS, attempts=1, proxy_mode='disabled',
                  connected=False, http_status=None, error_class=None,
                  started_at=datetime.now(timezone.utc).isoformat())
    try:
        # An awaitable context manager, not async iteration (which would retry).
        async with asyncio.timeout(25):
            async with connector(PUBLIC_OPTIONS_WS, proxy=None, open_timeout=25,
                                 ping_interval=None, ping_timeout=None,
                                 close_timeout=2, compression=None,
                                 max_size=65536, max_queue=1) as ws:
                result['connected'] = True
                result['http_status'] = 101
                response = getattr(ws, 'response', None)
                headers = getattr(response, 'headers', None)
                if headers is not None:
                    result['server'] = str(headers.get('Server', ''))[:128]
                    result['cf_ray'] = str(headers.get('CF-Ray', ''))[:128]
    except Exception as exc:
        result['error_class'] = type(exc).__name__
        response = getattr(exc, 'response', None)
        status = getattr(response, 'status_code', None)
        if isinstance(status, int) and not isinstance(status, bool):
            result['http_status'] = status
        # Never stringify exceptions or dump response/request headers.
        headers = getattr(response, 'headers', None)
        if headers is not None:
            result['server'] = str(headers.get('Server', ''))[:128]
            result['cf_ray'] = str(headers.get('CF-Ray', ''))[:128]
    result['elapsed_seconds'] = round(time.monotonic()-started, 3)
    return result
