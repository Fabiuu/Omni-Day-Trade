"""Version-bound STOP/write experiment. NOT wired to Session, host or buy.

Only owns local STOP linearization with one unfragmented frame on an already
open, dedicated connection. No account/auth/quote/risk authority is implied.
The future single owner must route UI STOP through stop(), not a loose file.
"""
import inspect
import threading
import websockets
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.connection import Connection
from websockets.client import ClientProtocol
from websockets.protocol import Protocol,OPEN


WEBSOCKETS_REQUIRED_VERSION = '17.4'


def websocket_version_supported():
    return websockets.__version__ == WEBSOCKETS_REQUIRED_VERSION


class WriteBoundaryError(RuntimeError):
    pass


def _sync(callback):
    if not callable(callback):raise WriteBoundaryError('synchronous_callback_required')
    result=callback()
    if inspect.isawaitable(result):
        if inspect.iscoroutine(result):result.close()
        raise WriteBoundaryError('awaitable_callback_forbidden')
    return result


class StopWriteBoundary:
    """One-way STOP, local to a future dedicated connection owner.

    All validation/persistence/write callbacks run without await under this lock.
    STOP acknowledged before a write owns the lock guarantees no later frame.
    STOP after write cannot retract bytes. Drain cancellation means UNKNOWN.
    """
    def __init__(self):
        self._lock=threading.RLock()
        self._stopped=False
        self._used=False
        self._inside=False

    @property
    def used(self):
        # v22x18 (Driver 07:31): True a partir do UNKNOWN persistido -
        # dai em diante o frame pode ter saido (nunca alegar no-buy).
        return self._used

    def stop(self,*,persist_stop):
        with self._lock:
            self._stopped=True
            _sync(persist_stop)
            return 'stopped'

    def _ready(self,ws):
        if self._stopped:raise WriteBoundaryError('stopped')
        if (not websocket_version_supported() or type(ws) is not ClientConnection
                or type(ws.protocol) is not ClientProtocol):
            raise WriteBoundaryError('unsupported_transport')
        if (ws.protocol.state is not OPEN or ws.transport.is_closing()
                or ws.send_in_progress is not None or ws.protocol.writes
                or ws.protocol.extensions or ws.protocol.debug):
            raise WriteBoundaryError('dedicated_open_unfragmented_transport_required')

    async def write_once(self,*,ws,text,final_guard,persist_unknown):
        """No retry after UNKNOWN is requested, even if frame/write/drain fails.

        Does not receive messages or decide settlement. Caller MUST retain the
        persisted unknown result until separately proven, not mark no-buy here.
        """
        if type(text) is not str or not text or len(text.encode('utf-8'))>4096:
            raise WriteBoundaryError('bounded_text_frame_required')
        payload=text.encode('utf-8')
        with self._lock:
            if self._inside or self._used:raise WriteBoundaryError('one_shot_boundary_used')
            self._inside=True
            try:
                self._ready(ws)
                if _sync(final_guard) is not True:raise WriteBoundaryError('final_guard_denied')
                self._ready(ws)
                self._used=True
                if _sync(persist_unknown) is not True:raise WriteBoundaryError('unknown_persistence_unconfirmed')
                if _sync(final_guard) is not True:raise WriteBoundaryError('final_guard_denied_after_persistence')
                self._ready(ws)
                # Fixed 17.4 paths, no await between final STOP check and write.
                # Compression/backlog/fragmentation are refused, not guessed.
                Protocol.send_text(ws.protocol,payload)
                Connection.send_data(ws)
            finally:
                self._inside=False
        # Once this await is reached the frame may already be on the wire.
        await Connection.drain(ws)
        return 'written_unreconciled'
