import pytest

from engine.bridge import contract as c
from engine.bridge import integration as i
from engine.bridge import poller as p

KEY = b"k" * 32
NOW = 1_800_000_000


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        return self.t


class FakeRelay:
    """Relay simulado em memória: nunca é chamado pelo PC, só responde."""

    def __init__(self, clock):
        self.clock, self.seq = clock, 0
        self.pending, self.acks = [], []
        self.down = False
        self.fail_post = False
        self.mute_beat = False
        self.fetches = 0

    def fetch(self):
        self.fetches += 1
        if self.down:
            raise ConnectionError("offline")
        self.seq += 1
        beat = p.make_beat(KEY, device="pc1", server_seq=self.seq,
                           server_ts=int(self.clock()))
        return {"beat": None if self.mute_beat else beat,
                "commands": list(self.pending)}

    def post_acks(self, results):
        if self.fail_post:
            raise ConnectionError("post failed")
        self.acks += results
        done = {r["id"] for r in results}
        self.pending = [x for x in self.pending if x["id"] not in done]


def build(tmp_path, stop=lambda: True):
    clock, calls = Clock(), []
    relay = FakeRelay(clock)
    latch = c.StopLatch()
    gate = c.CommandGate(KEY, owner="dono", device="pc1",
                         db_path=tmp_path / "j.db",
                         stop_callback=lambda: calls.append(1) or i.stop_ack(latch)(),
                         clock=clock, latch=latch)
    return clock, relay, gate, latch, calls, p.PollClient(gate, relay, KEY, clock=clock)


def cmd(command="STOP_ALL", nonce="n1", now=NOW, params=None):
    return c.make_command(command, params or {}, KEY, owner="dono",
                          device="pc1", expected_version=0, nonce=nonce,
                          now=now)


def test_poll_executes_stop_and_acks(tmp_path):
    clock, relay, gate, latch, calls, cl = build(tmp_path)
    relay.pending = [cmd()]
    out = cl.poll_once()
    assert out["ok"] and out["next_delay_s"] == p.POLL_INTERVAL_S
    assert relay.acks[0]["state"] == "executed" and latch.stopped
    assert cl.link()["state"] == "CONECTADO"


def test_stop_all_runs_before_other_commands(tmp_path):
    clock, relay, gate, latch, calls, cl = build(tmp_path)
    relay.pending = [cmd("READ_STATUS", "a"), cmd("STOP_ALL", "b")]
    cl.poll_once()
    assert relay.acks[0].get("stopped") is True


def test_failed_post_then_redelivery_is_replay_not_reexecution(tmp_path):
    clock, relay, gate, latch, calls, cl = build(tmp_path)
    relay.pending = [cmd()]
    relay.fail_post = True
    cl.poll_once()
    assert len(calls) == 1 and relay.pending  # relay ainda tem o comando
    relay.fail_post = False
    cl.poll_once()
    assert len(calls) == 1  # não executou de novo
    assert relay.acks[0].get("replay") is True and not relay.pending


def test_fetch_failure_backoff_grows_capped_and_link_goes_offline(tmp_path):
    clock, relay, gate, latch, calls, cl = build(tmp_path)
    assert cl.poll_once()["ok"]
    relay.down = True
    delays = []
    for _ in range(12):
        out = cl.poll_once()
        assert out["ok"] is False
        delays.append(out["next_delay_s"])
    assert delays[:4] == [5.0, 10.0, 20.0, 40.0] and max(delays) == 300.0
    clock.t += 130
    link = cl.link()
    assert link["state"] == "OFFLINE" and link["allow_new_entries"] is False
    relay.down = False
    assert cl.poll_once()["next_delay_s"] == p.POLL_INTERVAL_S  # backoff zera
    assert cl.link()["state"] == "CONECTADO"


def test_empty_response_without_valid_beat_does_not_count_as_alive(tmp_path):
    clock, relay, gate, latch, calls, cl = build(tmp_path)
    relay.mute_beat = True
    assert cl.poll_once()["ok"] is False
    assert cl.link()["state"] == "OFFLINE"


def test_beat_replay_old_seq_wrong_key_stale_time_rejected(tmp_path):
    clock, relay, gate, latch, calls, cl = build(tmp_path)
    good = relay.fetch()
    relay.fetch = lambda: good
    assert cl.poll_once()["ok"]
    assert cl.poll_once()["ok"] is False  # mesma batida de novo
    relay.fetch = lambda: {"beat": p.make_beat(b"z" * 32, device="pc1",
                           server_seq=99, server_ts=NOW), "commands": []}
    assert cl.poll_once()["ok"] is False
    relay.fetch = lambda: {"beat": p.make_beat(KEY, device="pc1",
                           server_seq=100, server_ts=NOW - 500), "commands": []}
    assert cl.poll_once()["ok"] is False
    relay.fetch = lambda: {"beat": p.make_beat(KEY, device="outro",
                           server_seq=101, server_ts=NOW), "commands": []}
    assert cl.poll_once()["ok"] is False


@pytest.mark.parametrize("resp", [None, 1, "x", [], {}, {"beat": 1},
                                  {"commands": "x"}])
def test_garbage_response_never_raises(tmp_path, resp):
    clock, relay, gate, latch, calls, cl = build(tmp_path)
    relay.fetch = lambda: resp
    assert cl.poll_once()["ok"] is False


def test_invalid_commands_rejected_and_command_cap(tmp_path):
    clock, relay, gate, latch, calls, cl = build(tmp_path)
    relay.pending = [cmd("READ_STATUS", f"n{k}") for k in range(30)]
    relay.pending[0]["params"] = {"token": "x"}
    cl.poll_once()
    assert len(relay.acks) == p.MAX_COMMANDS
    assert any(a["state"] == "rejected" for a in relay.acks)
    relay.pending = ["lixo", None, {"command": "STOP_ALL"}]
    cl.poll_once()
    assert not latch.stopped


def test_stale_link_blocks_entries_but_reconnect_does_not_rearm(tmp_path):
    clock, relay, gate, latch, calls, cl = build(tmp_path)
    relay.pending = [cmd()]
    cl.poll_once()
    relay.down = True
    clock.t += 200
    assert c.allow_new_entries(latch, cl.link()) is False
    relay.down = False
    cl.poll_once()
    assert cl.link()["allow_new_entries"] is True
    assert c.allow_new_entries(latch, cl.link()) is False  # latch segue


def test_module_has_no_network_process_or_listener_imports():
    import ast
    import pathlib
    src = pathlib.Path(p.__file__).read_text()
    mods = set()
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module.split(".")[0])
    assert not (mods & {"socket", "socketserver", "http", "asyncio",
                        "subprocess", "os", "ssl", "urllib", "requests",
                        "websockets", "threading"})
