"""Ponte dedicada UI v7 -> DemoOwnerStop; OFF por padrao; sem servidor HTTP/IPC proprio; autenticacao UI->dono NAO resolvida (loopback apenas); nunca altera /stop /start legados; sem segredos/identificadores em retornos."""
from engine.application.forex_demo_owner_stop import DemoOwnerStop


class DemoStopBridge:
    def __init__(self, *, stop_command):
        if type(stop_command) is not DemoOwnerStop:
            raise ValueError('explicit_demo_owner_stop_required')
        self._command = stop_command

    async def __call__(self) -> dict:
        try:
            result = await self._command()
        except Exception:
            return dict(
                stopped=False,
                ack=False,
                environment='demo',
                error='stop_bridge_error'
            )
        if not isinstance(result, dict) or result.get('stopped') is not True \
                or result.get('persistent_kill') is not True:
            return dict(
                stopped=False,
                ack=False,
                environment='demo',
                error='stop_bridge_error'
            )
        return dict(
            stopped=True,
            ack=True,
            persistent_kill=True,
            environment='demo',
            execution_allowed=False,
            purchase_allowed=False
        )


def create_demo_stop_bridge(*, enabled=False, **kwargs):
    if type(enabled) is not bool:
        raise ValueError('strict_stop_bridge_flag_required')
    if not enabled:
        return None
    return DemoStopBridge(**kwargs)
