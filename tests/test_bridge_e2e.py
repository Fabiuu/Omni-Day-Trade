"""PC poller <-> relay simulado <-> celular simulado, tudo em memória."""
import pytest

from engine.bridge import contract as c
from engine.bridge import integration as i
from engine.bridge import poller as p
from engine.bridge.relay_ref import RelayRef

KEY = b"k" * 32
NOW = 1_800_000_000


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Net:
    """Rede entre PC e relay: pode cair, perder ACK."""

    def __init__(self, relay):
        self.relay, self.down, self.drop_ack = relay, False, False
        self.dup_commands = False

    def fetch(self):
        if self.down:
            raise ConnectionError("relay fora")
        r = self.relay.poll()
        if self.dup_commands:
            r["commands"] = r["commands"] * 2
        return r

    def post_acks(self, results):
        if self.down or self.drop_ack:
            raise ConnectionError("ack perdido")
        self.relay.post_acks(results)


class Exec:
    def __init__(self):
        self.orders = 0

    async def execute(self, d):
        self.orders += 1
        return "o"

    async def wait_result(self, o):
        return "r"

    async def recover_open_orders(self):
        return []


def world(tmp_path, stop=None, pc_clock=None):
    relay_clock = Clock()
    pc_clock = pc_clock or relay_clock
    relay = RelayRef(KEY, device="pc1", owner="dono", clock=relay_clock)
    net = Net(relay)
    latch, stops = c.StopLatch(), []
    ack = i.stop_ack(latch)
    gate = c.CommandGate(
        KEY, owner="dono", device="pc1", db_path=tmp_path / "j.db",
        stop_callback=stop or (lambda: stops.append(1) or ack()),
        clock=pc_clock, latch=latch)
    cl = p.PollClient(gate, net, KEY, clock=pc_clock)
    ex = Exec()
    guarded = i.GuardedExecutor(ex, latch, cl.link)
    return relay_clock, pc_clock, relay, net, latch, stops, cl, ex, guarded


def order(g):
    import asyncio
    return asyncio.run(g.execute("d"))


def test_happy_path_phone_stop_all_end_to_end(tmp_path):
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path)
    cl.poll_once()
    assert order(g) == "o"
    r = relay.panel_command("STOP_ALL")
    assert relay.panel_state()["commands"][r["id"]] == "queued"
    cl.poll_once()
    assert relay.panel_state()["commands"][r["id"]] == "acked"
    with pytest.raises(i.EntriesBlocked):
        order(g)
    assert ex.orders == 1 and latch.stopped


def test_short_outage_stop_all_still_delivered_after_reconnect(tmp_path):
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path)
    cl.poll_once()
    r = relay.panel_command("STOP_ALL")  # enfileirado antes da queda
    net.down = True
    for _ in range(3):
        assert cl.poll_once()["ok"] is False
    rc.t += 60                           # < validade de 120 s do STOP_ALL
    net.down = False
    cl.poll_once()
    assert relay.panel_state()["commands"][r["id"]] == "acked" and stops == [1]
    assert latch.stopped


def test_long_outage_expires_stop_all_panel_shows_it_and_entries_resume(tmp_path):
    """Limite conhecido: STOP_ALL enfileirado que expira durante uma queda
    longa NAO executa depois (anti-replay). O painel mostra 'expired' e dono
    precisa reenviar; enquanto o link estava OFFLINE as entradas ficaram
    bloqueadas, mas ao reconectar elas voltam se ninguem reenviar."""
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path)
    cl.poll_once()
    r = relay.panel_command("STOP_ALL")
    net.down = True
    for _ in range(3):
        assert cl.poll_once()["ok"] is False
    rc.t += 130
    assert relay.panel_state()["link"]["state"] == "OFFLINE"
    with pytest.raises(i.EntriesBlocked):
        order(g)
    net.down = False
    cl.poll_once()
    assert relay.panel_state()["commands"][r["id"]] == "expired"
    assert stops == [] and not latch.stopped
    assert order(g) == "o"               # entradas voltam: reenviar STOP_ALL
    r2 = relay.panel_command("STOP_ALL")
    cl.poll_once()
    assert relay.panel_state()["commands"][r2["id"]] == "acked"
    with pytest.raises(i.EntriesBlocked):
        order(g)


def test_relay_down_without_stop_resumes_entries_after_reconnect(tmp_path):
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path)
    cl.poll_once()
    net.down = True
    cl.poll_once()
    rc.t += 130
    with pytest.raises(i.EntriesBlocked):
        order(g)
    net.down = False
    cl.poll_once()
    assert order(g) == "o"


def test_duplicate_delivery_and_lost_ack_execute_once(tmp_path):
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path)
    cl.poll_once()
    r = relay.panel_command("STOP_ALL")
    net.dup_commands, net.drop_ack = True, True
    cl.poll_once()                      # duas copias, ACK perdido
    assert stops == [1]
    assert relay.panel_state()["commands"][r["id"]] == "delivered"
    net.dup_commands, net.drop_ack = False, False
    cl.poll_once()                      # relay reentrega, gate responde replay
    assert stops == [1]
    assert relay.panel_state()["commands"][r["id"]] == "acked"


def test_stop_all_without_local_ack_is_uncertain_and_never_resent(tmp_path):
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(
        tmp_path, stop=lambda: None)
    cl.poll_once()
    r = relay.panel_command("STOP_ALL")
    cl.poll_once()
    assert relay.panel_state()["commands"][r["id"]] == "uncertain"
    assert latch.stopped
    with pytest.raises(i.EntriesBlocked):
        order(g)
    for _ in range(3):
        out = cl.poll_once()
        assert out["results"] == []     # relay nao reenviou
    assert relay.commands[r["id"]]["result"]["reason"] == "no_local_ack"


def test_pc_clock_ahead_beyond_tolerance_goes_offline(tmp_path):
    relay_clock = Clock()
    pcc = Clock(NOW + 200)
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path, pc_clock=pcc)
    assert cl.poll_once()["ok"] is False
    assert cl.link()["state"] == "OFFLINE"
    with pytest.raises(i.EntriesBlocked):
        order(g)
    pcc.t = NOW  # relogio corrigido
    assert cl.poll_once()["ok"] is True
    assert order(g) == "o"


def test_pc_clock_behind_beyond_tolerance_goes_offline(tmp_path):
    pcc = Clock(NOW - 200)
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path, pc_clock=pcc)
    assert cl.poll_once()["ok"] is False
    with pytest.raises(i.EntriesBlocked):
        order(g)


@pytest.mark.parametrize("skew", [-50, -10, 10, 50])
def test_small_clock_skew_still_lets_stop_all_work(tmp_path, skew):
    pcc = Clock(NOW + skew)
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path, pc_clock=pcc)
    assert cl.poll_once()["ok"] is True
    r = relay.panel_command("STOP_ALL")
    cl.poll_once()
    assert relay.panel_state()["commands"][r["id"]] == "acked"
    assert latch.stopped


def test_expired_command_after_long_outage_is_not_executed(tmp_path):
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path)
    cl.poll_once()
    r = relay.panel_command("READ_STATUS")
    net.down = True
    rc.t += 400
    net.down = False
    cl.poll_once()
    assert relay.panel_state()["commands"][r["id"]] == "expired"
    assert stops == []


def test_unsupported_phone_commands_never_reach_the_queue(tmp_path):
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path)
    for cmd in ("START_DEMO", "SET_RISK", "REAL", "SHELL"):
        assert relay.panel_command(cmd)["accepted"] is False
    assert relay.panel_command("READ_STATUS", {"token": "x"})["accepted"] is True
    cl.poll_once()  # gate do PC rejeita conteudo proibido
    st = relay.panel_state()["commands"]
    assert list(st.values()) == ["rejected"]


def test_batch_telemetry_reaches_panel_with_age_and_gap(tmp_path):
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path)
    snap = {"engine_state": "RUNNING", "mode": "DEMO"}
    b1 = c.build_batch(1, [], KEY, event_ts=NOW, sent_ts=NOW,
                       engine_version="x", config_version=1, snapshot=snap)
    assert relay.post_batch(b1)["ok"] is True
    assert relay.post_batch(b1)["reason"] == "out_of_sequence"
    rc.t += 30
    assert relay.panel_state()["snapshot_age_s"] == 30
    b3 = c.build_batch(3, [], KEY, event_ts=NOW, sent_ts=NOW,
                       engine_version="x", config_version=1, snapshot=snap)
    assert relay.post_batch(b3)["gap"] is True and relay.gaps == 1
    bad = c.build_batch(4, [], KEY, event_ts=NOW, sent_ts=NOW,
                        engine_version="x", config_version=1,
                        snapshot={"mode": "DEMO", "services": {"x": 1}})
    assert relay.post_batch(bad)["reason"] == "snapshot_services"


def test_panel_never_shows_running_when_beat_is_stale(tmp_path):
    rc, pcc, relay, net, latch, stops, cl, ex, g = world(tmp_path)
    cl.poll_once()
    assert relay.panel_state()["link"]["state"] == "CONECTADO"
    rc.t += 121
    st = relay.panel_state()
    assert st["link"]["state"] == "OFFLINE" and st["link"]["age_s"] >= 120
