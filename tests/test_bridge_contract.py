import ast
import pathlib

import pytest

from engine.bridge import contract as c

KEY = b"k" * 32
NOW = 1_800_000_000


def mk(tmp_path, stop=lambda: True, status=lambda: {"engine": "ok"}, now=NOW,
       version=1):
    return c.CommandGate(KEY, owner="dono", device="pc1",
                         db_path=tmp_path / "j.db", stop_callback=stop,
                         status_callback=status, version_callback=lambda: version,
                         clock=lambda: now)


def cmd(command="STOP_ALL", params=None, nonce="n1", now=NOW, version=1,
        validity=60, owner="dono", device="pc1", key=KEY):
    return c.make_command(command, params or {}, key, owner=owner,
                          device=device, expected_version=version,
                          nonce=nonce, now=now, validity_s=validity)


def test_stop_all_executes_with_local_ack_and_latches(tmp_path):
    g = mk(tmp_path)
    r = g.handle(cmd())
    assert r["state"] == "executed" and r["ack"] == "local"
    assert g.latch.stopped


def test_stop_without_local_ack_is_uncertain_but_blocks_entries(tmp_path):
    g = mk(tmp_path, stop=lambda: None)
    assert g.handle(cmd())["state"] == "uncertain"
    assert g.latch.stopped


def test_stop_callback_error_is_uncertain_not_retried(tmp_path):
    calls = []

    def boom():
        calls.append(1)
        raise RuntimeError("x")
    g = mk(tmp_path, stop=boom)
    c1 = cmd()
    assert g.handle(c1)["state"] == "uncertain"
    assert g.handle(c1).get("replay") is True
    assert len(calls) == 1


def test_replay_same_id_and_same_nonce_never_reexecutes(tmp_path):
    calls = []
    g = mk(tmp_path, stop=lambda: calls.append(1) or True)
    first = cmd()
    g.handle(first)
    again = g.handle(first)
    assert again["replay"] is True and again["state"] == "executed"
    other = cmd(nonce="n1", now=NOW + 1)  # mesmo nonce, outro id
    assert g.handle(other).get("replay") is True
    assert len(calls) == 1


def test_replay_survives_restart(tmp_path):
    calls = []
    g = mk(tmp_path, stop=lambda: calls.append(1) or True)
    first = cmd()
    g.handle(first)
    g2 = mk(tmp_path, stop=lambda: calls.append(1) or True)
    assert g2.handle(first).get("replay") is True
    assert len(calls) == 1


def test_expired_command_rejected(tmp_path):
    g = mk(tmp_path, now=NOW + 61)
    r = g.handle(cmd(validity=60))
    assert r["state"] == "rejected" and r["reason"] == "expired"
    assert not g.latch.stopped


def test_tampered_signature_and_params_rejected(tmp_path):
    g = mk(tmp_path)
    bad = cmd("READ_STATUS")
    bad["params"] = {"x": 1}
    assert g.handle(bad)["reason"] == "bad_signature"
    assert g.handle(cmd(key=b"z" * 32))["reason"] == "bad_signature"


def test_wrong_owner_and_device_rejected(tmp_path):
    g = mk(tmp_path)
    assert g.handle(cmd(owner="outro"))["reason"] == "wrong_owner"
    assert g.handle(cmd(device="pc2", nonce="n2"))["reason"] == "wrong_device"


@pytest.mark.parametrize("command", ["START_DEMO", "SET_RISK", "SHELL", "REAL"])
def test_out_of_scope_commands_rejected(tmp_path, command):
    g = mk(tmp_path)
    c0 = cmd("READ_STATUS")
    c0["command"] = command
    assert g.handle(c0)["state"] == "rejected"
    with pytest.raises(ValueError):
        c.make_command(command, {}, KEY, owner="dono", device="pc1",
                       expected_version=1, nonce="x", now=NOW)


@pytest.mark.parametrize("params", [
    {"real": True}, {"account": {"is_virtual": 0}}, {"api_token": "x"},
    {"url": "http://x"}, {"cmd": "dir"}, {"deep": [{"password": "x"}]},
])
def test_forbidden_params_rejected(tmp_path, params):
    g = mk(tmp_path)
    assert g.handle(cmd("READ_STATUS", params, nonce="p"))["reason"] == "forbidden_content"


def test_stop_all_takes_no_params(tmp_path):
    g = mk(tmp_path)
    assert g.handle(cmd(params={"a": 1}))["reason"] == "stop_takes_no_params"


def test_read_status_version_mismatch_but_stop_ignores_version(tmp_path):
    g = mk(tmp_path, version=2)
    assert g.handle(cmd("READ_STATUS", version=1, nonce="a"))["reason"] == "version_mismatch"
    assert g.handle(cmd("STOP_ALL", version=1, nonce="b"))["state"] == "executed"


def test_unsanitized_status_not_returned(tmp_path):
    g = mk(tmp_path, status=lambda: {"api_key": "x"})
    r = g.handle(cmd("READ_STATUS", nonce="s"))
    assert r["state"] == "uncertain" and "api_key" not in str(r)


def test_malformed_never_raises(tmp_path):
    g = mk(tmp_path)
    for junk in (None, 1, "x", [], {}, {"id": 1}):
        assert g.handle(junk)["state"] == "rejected"


def test_remote_cannot_rearm_only_local_ack(tmp_path):
    g = mk(tmp_path)
    g.handle(cmd())
    g.handle(cmd("READ_STATUS", nonce="r"))
    assert g.latch.stopped
    assert g.latch.rearm_local(False) is False and g.latch.stopped
    assert g.latch.rearm_local("sim") is False and g.latch.stopped
    assert g.latch.rearm_local(True) is True and not g.latch.stopped


def test_batch_roundtrip_sequence_and_replay():
    b = c.build_batch(1, [{"t": 1}], KEY, event_ts=NOW, sent_ts=NOW + 1,
                      engine_version="x", config_version=1)
    assert c.verify_batch(b, KEY, 0) == {"ok": True, "gap": False, "seq": 1}
    assert c.verify_batch(b, KEY, 1)["reason"] == "out_of_sequence"
    b3 = c.build_batch(3, [], KEY, event_ts=NOW, sent_ts=NOW,
                       engine_version="x", config_version=1)
    assert c.verify_batch(b3, KEY, 1)["gap"] is True
    b["events"] = [{"t": 2}]
    assert c.verify_batch(b, KEY, 0)["reason"] == "bad_signature"


def test_batch_rejects_secrets_real_and_limits():
    kw = dict(event_ts=1, sent_ts=1, engine_version="x", config_version=1)
    with pytest.raises(ValueError):
        c.build_batch(1, [{"token": "x"}], KEY, **kw)
    with pytest.raises(ValueError):
        c.build_batch(1, [{"is_virtual": 0}], KEY, **kw)
    with pytest.raises(ValueError):
        c.build_batch(1, [{}] * 201, KEY, **kw)
    with pytest.raises(ValueError):
        c.build_batch(1, [{"a": "x" * 70_000}], KEY, **kw)


def test_link_state_never_shows_frozen_running():
    assert c.link_state(None, 100.0)["state"] == "OFFLINE"
    assert c.link_state(100.0, 150.0) == {"state": "CONECTADO", "age_s": 50.0,
                                          "allow_new_entries": True}
    stale = c.link_state(100.0, 300.0)
    assert stale["state"] == "OFFLINE" and stale["allow_new_entries"] is False
    assert c.link_state(200.0, 100.0)["state"] == "OFFLINE"


def test_entries_blocked_by_latch_or_stale_link():
    latch = c.StopLatch()
    ok = c.link_state(100.0, 110.0)
    assert c.allow_new_entries(latch, ok) is True
    latch.trip()
    assert c.allow_new_entries(latch, ok) is False
    assert c.allow_new_entries(c.StopLatch(), c.link_state(None, 1.0)) is False


def test_short_key_rejected():
    with pytest.raises(ValueError):
        c.make_command("STOP_ALL", {}, b"short", owner="a", device="b",
                       expected_version=1, nonce="n", now=NOW)


def test_module_is_outbound_only_no_network_or_process_imports():
    src = pathlib.Path(c.__file__).read_text()
    banned = {"socket", "socketserver", "http", "asyncio", "subprocess",
              "os", "winreg", "ssl", "urllib", "requests", "websockets"}
    mods = set()
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module.split(".")[0])
    assert not (mods & banned)


def test_real_repo_status_fields_pass_but_realized_is_not_blocked():
    status = {"status": "ok", "detail": "x", "mode": "demo", "uptime_s": 5,
              "last_activity_age_s": 1.0, "ws_connected": True, "stale": False,
              "deriv_ticks": 1, "deriv_candles": 2, "rss_sentiment": {},
              "economic_calendar": {}, "market_context": {},
              "realized_profit": 1.5}
    assert c.find_forbidden(status) is None
    for bad in ({"real_mode": 1}, {"apiKey": 1}, {"api_key": 1},
                {"Authorize": 1}, {"loginid": "VRTC1234"}, {"access_key": 1}):
        assert c.find_forbidden(bad), bad


def test_command_created_within_skew_tolerance_is_accepted_and_beyond_rejected(tmp_path):
    g = mk(tmp_path, now=NOW - 50)          # relogio do PC atrasado 50 s
    assert g.handle(cmd(now=NOW))["state"] == "executed"
    g2 = mk(tmp_path, now=NOW - 200)
    assert g2.handle(cmd(nonce="nx", now=NOW))["reason"] == "future"


# ---- latch persistente (F6): sobrevive a reinicio, só rearm_local libera ----
def _restart(tmp_path, stop=lambda: True):
    return c.CommandGate(KEY, owner="dono", device="pc1",
                         db_path=tmp_path / "j.db", stop_callback=stop,
                         version_callback=lambda: 1, clock=lambda: NOW)


def test_latch_restored_after_restart_and_replay_does_not_reexecute(tmp_path):
    calls = []
    g = mk(tmp_path, stop=lambda: calls.append(1) or True)
    first = cmd()
    g.handle(first)
    g2 = _restart(tmp_path, stop=lambda: calls.append(1) or True)
    assert g2.latch.stopped is True          # restaurado do disco
    assert g2.handle(first).get("replay") is True
    assert g2.latch.stopped is True and len(calls) == 1


def test_uncertain_stop_also_survives_restart(tmp_path):
    g = mk(tmp_path, stop=lambda: None)
    g.handle(cmd())
    assert _restart(tmp_path).latch.stopped is True


def test_crash_between_journal_and_trip_is_restored_fail_closed(tmp_path):
    g = mk(tmp_path)
    cm = cmd()
    g.conn.execute("INSERT INTO journal VALUES (?,?,?,?,?,?)",
                   (cm["id"], cm["nonce"], "STOP_ALL", cm["expires_at"],
                    "received", "{}"))
    g.conn.commit()                           # processo morreu aqui
    assert _restart(tmp_path).latch.stopped is True


def test_only_local_rearm_clears_and_it_persists_across_restart(tmp_path):
    g = mk(tmp_path)
    g.handle(cmd())
    g2 = _restart(tmp_path)
    assert g2.latch.rearm_local(False) is False
    assert _restart(tmp_path).latch.stopped is True
    assert g2.latch.rearm_local(True) is True
    assert _restart(tmp_path).latch.stopped is False
    # STOP antigo no journal nao religa o latch depois do rearm local
    assert _restart(tmp_path).latch.stopped is False


def test_fresh_install_starts_not_stopped(tmp_path):
    assert _restart(tmp_path).latch.stopped is False


def test_corrupt_latch_store_fails_closed(tmp_path):
    g = mk(tmp_path)
    g.conn.execute("DROP TABLE latch_state")
    g.conn.execute("CREATE TABLE latch_state (junk TEXT)")
    g.conn.commit()
    assert _restart(tmp_path).latch.stopped is True


def test_guarded_executor_blocks_after_restart(tmp_path):
    import asyncio
    from engine.bridge import integration as i

    class Ex:
        async def execute(self, d):
            return "o"
    g = mk(tmp_path)
    g.handle(cmd())
    g2 = _restart(tmp_path)
    ge = i.GuardedExecutor(Ex(), g2.latch,
                           lambda: {"allow_new_entries": True})
    with pytest.raises(i.EntriesBlocked):
        asyncio.run(ge.execute("d"))


def test_persist_failure_still_stops_in_memory_and_rearm_fails_closed(tmp_path):
    g = mk(tmp_path)
    g.conn.close()                            # armazenamento indisponivel
    g.latch.trip()
    assert g.latch.stopped is True            # parada em memoria nao falha
    assert g.latch.rearm_local(True) is False  # nao libera sem gravar
    assert g.latch.stopped is True
