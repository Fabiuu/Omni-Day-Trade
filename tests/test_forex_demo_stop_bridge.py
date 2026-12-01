"""Testes da ponte STOP dedicada UI v7 -> DemoOwnerStop (default OFF, fail-closed)."""
import pytest

from engine.application.forex_demo_stop_bridge import DemoStopBridge, create_demo_stop_bridge
from engine.application.forex_demo_owner_stop import DemoOwnerStop


class _FakeStop(DemoOwnerStop):
    """Subclass para satisfazer type() exato? Nao: bridge exige tipo exato."""
    pass


class _FakeCommand:
    def __init__(self, result=None, exc=None):
        self._result = result
        self._exc = exc
        self.calls = 0

    async def __call__(self):
        self.calls += 1
        if self._exc is not None:
            raise self._exc
        return self._result


def _real_typed_command(monkeypatch, result=None, exc=None):
    """Instancia DemoOwnerStop sem rodar __init__; __call__ patchado na classe."""
    cmd = DemoOwnerStop.__new__(DemoOwnerStop)
    calls = []

    async def _call(self):
        calls.append(1)
        if exc is not None:
            raise exc
        return result

    monkeypatch.setattr(DemoOwnerStop, "__call__", _call)
    return cmd, calls


def test_default_off_returns_none():
    assert create_demo_stop_bridge() is None
    assert create_demo_stop_bridge(enabled=False) is None


def test_strict_flag():
    for bad in (1, "true", None):
        with pytest.raises(ValueError, match="strict_stop_bridge_flag_required"):
            create_demo_stop_bridge(enabled=bad)


def test_wrong_command_type_rejected():
    for bad in (None, _FakeCommand(), "stop", 42):
        with pytest.raises(ValueError, match="explicit_demo_owner_stop_required"):
            create_demo_stop_bridge(enabled=True, stop_command=bad)


def test_subclass_rejected():
    with pytest.raises(ValueError, match="explicit_demo_owner_stop_required"):
        create_demo_stop_bridge(enabled=True, stop_command=_FakeStop.__new__(_FakeStop))


@pytest.mark.asyncio
async def test_success_delegates_and_returns_ack(monkeypatch):
    cmd, calls = _real_typed_command(monkeypatch, result={"stopped": True, "persistent_kill": True})
    bridge = create_demo_stop_bridge(enabled=True, stop_command=cmd)
    r = await bridge()
    assert calls == [1]
    assert r == dict(stopped=True, ack=True, persistent_kill=True, environment="demo",
                     execution_allowed=False, purchase_allowed=False)


@pytest.mark.asyncio
async def test_exception_returns_structured_failure(monkeypatch):
    cmd, _ = _real_typed_command(monkeypatch, exc=RuntimeError("stop_requires_same_owner_loop"))
    bridge = create_demo_stop_bridge(enabled=True, stop_command=cmd)
    r = await bridge()
    assert r["stopped"] is False and r["ack"] is False
    assert r["error"] == "stop_bridge_error"
    assert "stop_requires_same_owner_loop" not in str(r)


@pytest.mark.asyncio
async def test_wrong_result_shape_returns_failure(monkeypatch):
    cmd, _ = _real_typed_command(monkeypatch, result={"stopped": False})
    bridge = create_demo_stop_bridge(enabled=True, stop_command=cmd)
    r = await bridge()
    assert r["stopped"] is False and r["ack"] is False
    cmd2, _ = _real_typed_command(monkeypatch, result="stopped")
    bridge2 = create_demo_stop_bridge(enabled=True, stop_command=cmd2)
    r2 = await bridge2()
    assert r2["stopped"] is False and r2["ack"] is False
