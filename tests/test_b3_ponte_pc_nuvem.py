"""B3: testes offline/desconexão primeiro — nada aqui toca rede, disco fora de
tmp_path ou segredos reais. Cobre a revisão do dev (TTL, chave >=32, schema
exato, fail-closed sem exceção, replay durável SQLite, fila com root imposto,
symlink guard, ack atômico)."""
import json
import os
import pytest
from engine.bridge.pc_cloud_bridge import (
    ALLOWED_COMMANDS, BridgeReceiver, HeartbeatMonitor, LocalQueue,
    MAX_PAYLOAD_BYTES, make_envelope, manual_command,
    RECONNECT_MAX_S, RECONNECT_BASE_S,
)

KEY = b"k" * 32
NOW = 1_793_978_400


def _rx(tmp_path):
    return BridgeReceiver(KEY, tmp_path / "replay.db", now=lambda: NOW)


def test_envelope_assinado_e_aceito(tmp_path):
    env = make_envelope("health_ping", {"node": "pc"}, KEY, now=NOW)
    assert _rx(tmp_path).receive(env)["status"] == "accepted"


def test_ttl_validacao():
    for bad in (0, -1, 86401, 1.5, float("nan"), float("inf"), "60", True):
        with pytest.raises(ValueError):
            make_envelope("health_ping", {}, KEY, now=NOW, ttl_s=bad)
    env = make_envelope("health_ping", {}, KEY, now=NOW, ttl_s=1)
    assert env["ttl_s"] == 1


def test_expiracao_com_now_maior_igual(tmp_path):
    env = make_envelope("health_ping", {}, KEY, now=NOW - 100, ttl_s=100)
    assert _rx(tmp_path).receive(env)["reason"] == "expired"  # now == expiry
    env2 = make_envelope("health_ping", {}, KEY, now=NOW - 99, ttl_s=100)
    (tmp_path / "b").mkdir()
    assert _rx(tmp_path / "b").receive(env2)["status"] == "accepted"


def test_chave_minima_32_bytes():
    with pytest.raises(ValueError):
        make_envelope("health_ping", {}, b"curta", now=NOW)
    with pytest.raises(ValueError):
        BridgeReceiver(b"curta", ":memory:")
    with pytest.raises(ValueError):
        make_envelope("health_ping", {}, "k" * 40, now=NOW)  # str não é bytes


def test_schema_exato_e_forma_malformada_sem_excecao(tmp_path):
    rx = _rx(tmp_path)
    assert rx.receive("lixo")["reason"] == "invalid_envelope"
    assert rx.receive(None)["reason"] == "invalid_envelope"
    assert rx.receive({})["reason"] == "invalid_envelope"
    env = make_envelope("health_ping", {}, KEY, now=NOW)
    extra = dict(env, hacker=1)
    assert rx.receive(extra)["reason"] == "invalid_envelope"  # campo a mais
    menos = {k: v for k, v in env.items() if k != "ttl_s"}
    assert rx.receive(menos)["reason"] == "invalid_envelope"  # campo a menos
    errado = dict(env, schema="omnidayt.bridge.v2")
    assert rx.receive(errado)["reason"] == "invalid_envelope"


def test_comando_fora_do_escopo_rejeitado(tmp_path):
    with pytest.raises(ValueError):
        make_envelope("place_order", {}, KEY, now=NOW)
    rx = _rx(tmp_path)
    env = make_envelope("health_ping", {}, KEY, now=NOW)
    env["command"] = "place_order"
    assert rx.receive(env)["reason"] == "command_out_of_scope"


def test_payload_limite_no_receiver(tmp_path):
    with pytest.raises(ValueError):
        make_envelope("health_ping", {"x": "y" * MAX_PAYLOAD_BYTES}, KEY, now=NOW)
    rx = _rx(tmp_path)
    env = make_envelope("health_ping", {}, KEY, now=NOW)
    env["payload"] = ["não", "dict"]
    assert rx.receive(env)["reason"] in ("invalid_field", "id_mismatch",
                                         "bad_signature")


def test_assinatura_errada_rejeitada(tmp_path):
    env = make_envelope("health_ping", {}, KEY, now=NOW)
    rx = BridgeReceiver(b"x" * 32, tmp_path / "r.db", now=lambda: NOW)
    assert rx.receive(env)["reason"] == "bad_signature"


def test_aceito_nao_mutavel_pelo_caller(tmp_path):
    rx = _rx(tmp_path)
    env = make_envelope("sync_candles", {"symbol": "XYZ1"}, KEY, now=NOW)
    assert rx.receive(env)["status"] == "accepted"
    env["payload"]["symbol"] = "HACKEADO"
    env["command"] = "place_order"
    assert rx.accepted[0]["payload"]["symbol"] == "XYZ1"
    assert rx.accepted[0]["command"] == "sync_candles"


def test_replay_idempotente_duravel(tmp_path):
    env = make_envelope("sync_candles", {"symbol": "XYZ1"}, KEY, now=NOW)
    assert _rx(tmp_path).receive(env)["status"] == "accepted"
    # "reinício": novo receiver sobre o mesmo SQLite lembra o replay
    assert _rx(tmp_path).receive(env)["status"] == "duplicate"
    assert _rx(tmp_path).receive(env)["status"] == "duplicate"


def test_fila_offline_root_imposto_e_ack_atomico(tmp_path):
    q = LocalQueue(tmp_path)
    e1 = make_envelope("sync_candles", {"symbol": "XYZ1"}, KEY, now=NOW)
    e2 = make_envelope("push_evidence", {"digest": "a" * 64}, KEY, now=NOW)
    q.enqueue(e1)
    manual_command("push_evidence", {"digest": "a" * 64}, KEY, q, now=NOW)
    assert q.enqueue(e1) == 2  # duplicado não entra de novo
    assert [e["id"] for e in LocalQueue(tmp_path).pending()] == [e1["id"], e2["id"]]
    assert q.ack([e1["id"]]) == 1  # reescrita tmp+rename
    assert [e["id"] for e in LocalQueue(tmp_path).pending()] == [e2["id"]]
    with pytest.raises(ValueError):
        LocalQueue(tmp_path / "nao-existe")


def test_fila_recusa_symlink(tmp_path):
    real = tmp_path / "real.jsonl"
    real.write_text("", encoding="utf-8")
    link = tmp_path / "bridge_queue.jsonl"
    os.symlink(str(real), str(link))
    with pytest.raises(ValueError):
        LocalQueue(tmp_path)
    link.unlink()
    q = LocalQueue(tmp_path)
    q.enqueue(make_envelope("health_ping", {}, KEY, now=NOW))
    os.replace(tmp_path / "bridge_queue.jsonl", tmp_path / "bak")
    os.symlink(str(tmp_path / "bak"), str(link))
    with pytest.raises(ValueError):
        q.enqueue(make_envelope("health_ping", {"x": 1}, KEY, now=NOW))


def test_linha_corrompida_na_fila_falha_fechado(tmp_path):
    q = LocalQueue(tmp_path)
    q.path.write_text('{"id":"ok","command":"health_ping"}\nNAO-JSON\n',
                      encoding="utf-8")
    with pytest.raises(ValueError):  # nunca descarta em silêncio
        q.pending()
    with pytest.raises(ValueError):  # ack também recusa antes de reescrever
        q.ack(["ok"])


def test_heartbeat_estados_e_backoff_com_teto():
    hb = HeartbeatMonitor(stale_after_s=120.0)
    assert hb.state(NOW) == "disconnected"
    hb.beat(NOW)
    assert hb.state(NOW + 119) == "connected"
    assert hb.state(NOW + 121) == "stale"
    assert hb.next_retry_s() == RECONNECT_BASE_S
    d = 0
    for _ in range(20):
        d = hb.next_retry_s()
    assert d == RECONNECT_MAX_S
    hb.beat(NOW + 200)
    assert hb.attempts == 0 and hb.next_retry_s() == RECONNECT_BASE_S


def test_comando_manual_enfileira_assinado(tmp_path):
    q = LocalQueue(tmp_path)
    r = manual_command("request_status", {"verbose": False}, KEY, q, now=NOW)
    assert r["queued"] and r["queue_size"] == 1
    assert _rx(tmp_path).receive(q.pending()[0])["status"] == "accepted"


def test_allowlist_minima():
    assert "place_order" not in ALLOWED_COMMANDS
    assert "shell" not in ALLOWED_COMMANDS
    assert len(ALLOWED_COMMANDS) == 4


def test_adversarial_tipos_maliciosos(tmp_path):
    rx = _rx(tmp_path)
    env = make_envelope("health_ping", {}, KEY, now=NOW)
    for cmd in ([], {}, 123, None):
        adulterado = dict(env, command=cmd)
        assert rx.receive(adulterado)["reason"] == "command_out_of_scope"
    uni = dict(env, signature="ássinâtürä")  # Unicode: sem TypeError
    assert rx.receive(uni)["reason"] == "bad_signature"
    rec = {}
    rec["self"] = rec  # JSON recursivo: sem RecursionError
    r = dict(env, payload=rec)
    assert rx.receive(r)["reason"] in ("invalid_field", "payload_limit")


def test_replay_recusa_com_capacidade_cheia(tmp_path, monkeypatch):
    import engine.bridge.pc_cloud_bridge as mod
    monkeypatch.setattr(mod, "MAX_SEEN_IDS", 3)
    rx = _rx(tmp_path)
    for i in range(3):
        env = make_envelope("sync_candles", {"n": i}, KEY, now=NOW)
        assert rx.receive(env)["status"] == "accepted"
    env = make_envelope("sync_candles", {"n": 99}, KEY, now=NOW)
    assert rx.receive(env)["reason"] == "replay_store_full"  # válidos intactos
    rx2 = _rx(tmp_path)  # registros válidos continuam bloqueando replay
    assert rx2.receive(make_envelope("sync_candles", {"n": 0}, KEY, now=NOW))[
        "status"] == "duplicate"


def test_heartbeat_nan_futuro_e_skew():
    hb = HeartbeatMonitor(stale_after_s=120.0)
    hb.beat(NOW)
    with pytest.raises(ValueError):
        hb.state(float("nan"))
    with pytest.raises(ValueError):
        hb.state(float("inf"))
    assert hb.state(NOW - 50) == "disconnected"  # skew: nunca conectado
    assert hb.state(NOW + 120) == "stale"        # now >= last_beat + TTL
    with pytest.raises(ValueError):
        hb.beat(float("nan"))


def test_queue_projected_byte_limit_fails_before_write(tmp_path,monkeypatch):
    import engine.bridge.pc_cloud_bridge as module
    queue=module.LocalQueue(tmp_path)
    env=module.make_envelope('health_ping',{'x':'x'*100},b'x'*32,now=100)
    monkeypatch.setattr(module,'MAX_QUEUE_FILE_BYTES',10)
    import pytest
    with pytest.raises(ValueError):queue.enqueue(env)
    assert not queue.path.exists()
