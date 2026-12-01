import asyncio
import json
import sqlite3
import websockets
import pytest
from engine.storage.db import connect
from engine.ui import protocol as p


def _db(tmp_path):
    return connect(str(tmp_path / 'u.sqlite'))


def test_snapshot_so_topicos_reais_sem_segredo(tmp_path):
    conn = _db(tmp_path)
    snap = p.snapshot(conn, now_ms=1)
    assert snap["topic"] == "state.snapshot" and snap["simulated"] is False
    assert set(snap["data"]) == {"account", "trades.history", "config"}
    assert snap["data"]["account"]["modo"] is None and snap["data"]["account"]["saldo"] is None
    assert not p._has_secret_key(snap)
    assert "datalore" not in json.dumps(snap)
    conn.close()


def test_comandos_validados_sem_sucesso_operacional(tmp_path):
    path = str(tmp_path / 'c.sqlite')
    _conn = connect(path)
    cmd = lambda d: p.handle_message(path, json.dumps({"topic": "command", "data": d}))["data"]
    r = cmd({"cmd": "parar_tudo"})
    assert r["ok"] is False and r["estado"] == "pendente_nao_integrado" and r["recebido"] is True
    assert _conn.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()[0] == "0"
    ok = {"cmd": "operar", "ativo": "R_100", "direcao": "CALL", "expiracao_s": 60, "valor": 1.0}
    assert cmd(ok)["erro"] == "execucao_nao_liberada" and cmd(ok)["ok"] is False
    assert cmd(dict(ok, direcao="X"))["erro"] == "parametros_invalidos"
    assert cmd(dict(ok, valor=True))["erro"] == "parametros_invalidos"
    assert cmd({"cmd": "set_mode", "modo": "REAL"})["erro"] == "nao_suportado"
    r = cmd({"cmd": "config.set", "path": "alerta_queda_whatsapp", "valor": True})
    assert r["estado"] == "pendente_nao_integrado" and r["ok"] is False
    assert p.topic_config(_conn)["alerta_queda_whatsapp"] is True
    assert cmd({"cmd": "config.set", "path": "deriv_token", "valor": "x"})["erro"] == "config_nao_permitida"
    assert cmd({"cmd": "config.set", "path": "alerta_queda_whatsapp", "valor": "sim"})["erro"] == "config_nao_permitida"
    assert cmd({"cmd": "config.testar_conexao", "alvo": "deriv"})["ok"] is False
    for bad in ("nao json", b"x" * 5000, json.dumps({"topic": "x"}), json.dumps([1])):
        assert p.handle_message(path, bad)["data"]["ok"] is False
    _conn.close()


def test_parar_tudo_nao_commita_pendencia_alheia(tmp_path):
    path = str(tmp_path / 'i.sqlite')
    caller = connect(path)
    caller.execute("INSERT OR REPLACE INTO engine_state(key,value) VALUES('alheio','1')")  # pendente, sem commit
    r = p.handle_message(path, json.dumps({"topic": "command", "data": {"cmd": "parar_tudo"}}))
    # a escrita isolada nao pode commitar a pendencia do caller (ou falha limpa por lock)
    other = sqlite3.connect(path)
    assert other.execute("SELECT 1 FROM engine_state WHERE key='alheio'").fetchone() is None
    assert r["data"]["erro"] in (None, "falha_ao_registrar")
    other.close()
    caller.rollback()
    caller.close()


def test_historico_ignora_legado_e_nao_inventa_lucro(tmp_path):
    from test_19_promocao_sombra import evidence
    conn = _db(tmp_path)
    evidence(conn, count=3, correct=3)
    assert len(p.topic_trades_history(conn)["items"]) == 3
    assert all(i["pnl"] is None for i in p.topic_trades_history(conn)["items"])
    conn.execute("UPDATE engine_state SET value='3' WHERE key='cut_epoch_signal_id'")
    assert p.topic_trades_history(conn)["items"] == []
    conn.close()


def test_readonly_nao_levanta_no_snapshot(tmp_path):
    c = sqlite3.connect(":memory:")  # sem tabelas
    snap = p.snapshot(c)  # nao levanta; topicos sem fonte ficam de fora
    assert "trades.history" not in snap["data"]


async def _auth(c, token):
    await c.send(json.dumps({"topic": "auth", "data": {"token": token}}))


@pytest.mark.asyncio
async def test_servidor_real_origin_token_e_papeis(tmp_path):
    from websockets.asyncio.client import connect as ws_connect
    from engine.ui.ws_server import serve, Capabilities
    path = str(tmp_path / 'ws.sqlite')
    connect(path).close()
    caps = Capabilities()
    good = "http://localhost:5173"
    server = await serve(path, caps, origins=[good], port=0, push_interval_s=60)
    port = server.sockets[0].getsockname()[1]
    assert server.sockets[0].getsockname()[0] == "127.0.0.1"
    url = f"ws://127.0.0.1:{port}/omni"
    try:
        # Origin errado/ausente: recusado no handshake (cross-site hijacking)
        for hdr in ({"Origin": "http://evil.example"}, {}):
            with pytest.raises(Exception):
                async with ws_connect(url, additional_headers=hdr, origin=None) as c:
                    await c.recv()
        # token errado: fecha sem snapshot
        async with ws_connect(url, origin=good) as c:
            await _auth(c, "errado")
            with pytest.raises(websockets.exceptions.ConnectionClosed):
                await c.recv()
        # leitura: snapshot, mas comando negado
        async with ws_connect(url, origin=good) as c:
            await _auth(c, caps.read)
            assert json.loads(await c.recv())["topic"] == "state.snapshot"
            await c.send(json.dumps({"topic": "command", "data": {"cmd": "parar_tudo"}}))
            assert json.loads(await c.recv())["data"]["erro"] == "sem_permissao_de_escrita"
        # escrita: recebido/pendente, nunca ok
        async with ws_connect(url, origin=good) as c:
            await _auth(c, caps.write)
            assert json.loads(await c.recv())["topic"] == "state.snapshot"
            await c.send(json.dumps({"topic": "command", "data": {"cmd": "parar_tudo"}}))
            res = json.loads(await c.recv())
            assert res["data"]["ok"] is False and res["data"]["estado"] == "pendente_nao_integrado"
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_serve_recusa_origins_vazio_e_host_externo(tmp_path):
    from engine.ui.ws_server import serve, Capabilities
    with pytest.raises(ValueError):
        await serve("x", Capabilities(), origins=[], port=0)
    with pytest.raises(ValueError):
        await serve("x", Capabilities(), origins=["*"], port=0)
    with pytest.raises(ValueError):
        await serve("x", Capabilities(), origins=["http://a"], host="0.0.0.0", port=0)


def test_tipos_invalidos_nao_levantam(tmp_path):
    path = str(tmp_path / 't.sqlite')
    connect(path).close()
    send = lambda d: p.handle_message(path, json.dumps({"topic": "command", "data": d}))["data"]
    assert send({"cmd": "config.set", "path": [], "valor": True})["erro"] == "config_nao_permitida"
    ok = {"cmd": "operar", "ativo": "R_100", "direcao": [], "expiracao_s": 60, "valor": 1}
    assert send(ok)["erro"] == "parametros_invalidos"
    assert send({"cmd": []})["erro"] == "comando_desconhecido"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["", "http://a/x", "http://a?q=1", "ftp://a", "a", "http://", "http://u@a"])
async def test_origin_invalida_recusada(bad, tmp_path):
    from engine.ui.ws_server import serve, Capabilities
    with pytest.raises(ValueError):
        await serve("x", Capabilities(), origins=[bad], port=0)


@pytest.mark.asyncio
async def test_pusher_falho_avisa_e_fecha(tmp_path):
    from websockets.asyncio.client import connect as ws_connect
    from engine.ui import ws_server
    path = str(tmp_path / 'f.sqlite')
    connect(path).close()
    caps = ws_server.Capabilities()
    server = await ws_server.serve(path, caps, origins=["http://localhost:1"], port=0, push_interval_s=0.05)
    port = server.sockets[0].getsockname()[1]
    orig = ws_server._snapshot_sync
    calls = {"n": 0}
    def flaky(db, *a):
        calls["n"] += 1
        if calls["n"] > 1:
            raise sqlite3.OperationalError("x")
        return orig(db, *a)
    ws_server._snapshot_sync = flaky
    try:
        async with ws_connect(f"ws://127.0.0.1:{port}/omni", origin="http://localhost:1") as c:
            await _auth(c, caps.read)
            await c.recv()
            msg = json.loads(await asyncio.wait_for(c.recv(), 3))
            assert msg["topic"] == "state.unavailable"
            with pytest.raises(websockets.exceptions.ConnectionClosed):
                await asyncio.wait_for(c.recv(), 3)
    finally:
        ws_server._snapshot_sync = orig
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_sessao_seq_heartbeat_e_absent(tmp_path):
    from websockets.asyncio.client import connect as ws_connect
    from engine.ui.ws_server import serve, Capabilities
    path = str(tmp_path / 'h.sqlite')
    connect(path).close()
    caps = Capabilities()
    server = await serve(path, caps, origins=["http://localhost:1"], port=0, push_interval_s=0.05)
    port = server.sockets[0].getsockname()[1]
    try:
        async with ws_connect(f"ws://127.0.0.1:{port}/omni", origin="http://localhost:1") as c:
            await _auth(c, caps.read)
            snap = json.loads(await c.recv())
            assert snap["topic"] == "state.snapshot" and snap["seq"] == 1 and snap["session_id"]
            assert set(snap["meta"]) == set(snap["data"]) and "absent" in snap
            assert all(m["observed_at"] is None and m["sampled_at"] for m in snap["meta"].values())
            msgs = [json.loads(await asyncio.wait_for(c.recv(), 3)) for _ in range(5)]
            assert [m["seq"] for m in msgs] == sorted(m["seq"] for m in msgs) and msgs[0]["seq"] > 1
            assert {m["session_id"] for m in msgs} == {snap["session_id"]}
            assert any(m["topic"] == "state.heartbeat" for m in msgs)
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_logs_nunca_vazam_mensagem_de_excecao(tmp_path, caplog):
    import logging
    from websockets.asyncio.client import connect as ws_connect
    from engine.ui import ws_server
    marker = "SYNTH_SECRET_MARKER_9f3a"
    path = str(tmp_path / 'l.sqlite')
    connect(path).close()
    caps = ws_server.Capabilities()
    server = await ws_server.serve(path, caps, origins=["http://localhost:1"], port=0, push_interval_s=0.05)
    port = server.sockets[0].getsockname()[1]
    orig = ws_server._snapshot_sync
    calls = {"n": 0}
    def boom(db, *_a):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError(f"token={marker}")
        return orig(db)
    ws_server._snapshot_sync = boom
    caplog.set_level(logging.DEBUG)
    try:
        async with ws_connect(f"ws://127.0.0.1:{port}/omni", origin="http://localhost:1") as c:
            await _auth(c, caps.read)
            await c.recv()
            with pytest.raises(websockets.exceptions.ConnectionClosed):
                while True:
                    await asyncio.wait_for(c.recv(), 3)
            await asyncio.sleep(0.2)
    finally:
        ws_server._snapshot_sync = orig
        server.close()
        await server.wait_closed()
    text = caplog.text + "".join(str(r.exc_info) for r in caplog.records if r.exc_info)
    assert marker not in text
    assert "pusher falhou: classe=RuntimeError" in text
    assert "Traceback" not in text


def test_motor_ligado_nunca_vem_da_flag(tmp_path):
    path = str(tmp_path / 'm.sqlite')
    conn = connect(path)
    assert p.topic_account(conn)["motor_ligado"] is None
    p.handle_message(path, json.dumps({"topic": "command", "data": {"cmd": "parar_tudo"}}))
    acc = p.topic_account(conn)
    assert acc["motor_ligado"] is None and acc["stop_solicitado"] is True
    conn.close()


def test_stop_solicitado_estrito(tmp_path):
    conn = connect(str(tmp_path / 's.sqlite'))
    for raw, want in (("0", True), ("1", False), ("", None), ("true", None), ("2", None)):
        conn.execute("INSERT OR REPLACE INTO engine_state(key,value) VALUES('running',?)", (raw,))
        assert p.topic_account(conn)["stop_solicitado"] is want, raw
    conn.execute("DELETE FROM engine_state WHERE key='running'")
    assert p.topic_account(conn)["stop_solicitado"] is None
    conn.close()


@pytest.mark.asyncio
async def test_homologacao_checklist_completo_passa():
    from engine.ui.homologacao import _checklist, ORIGIN_DEFAULT, main
    res = await _checklist(ORIGIN_DEFAULT)
    assert len(res) >= 20 and all(ok for _, ok in res), [n for n, ok in res if not ok]
    assert main(["--serve"]) == 2  # sem a flag de sandbox descartavel: recusa


@pytest.mark.parametrize("kw", [{"port": -1}, {"port": 70000}, {"port": "8787"}, {"port": True},
                                {"push_interval_s": 0}, {"push_interval_s": 0.001}, {"push_interval_s": float("inf")},
                                {"push_interval_s": float("nan")}, {"push_interval_s": True}, {"push_interval_s": 10**6}])
@pytest.mark.asyncio
async def test_porta_e_intervalo_validados(kw):
    from engine.ui.ws_server import serve, Capabilities
    args = dict(origins=["http://127.0.0.1:8788"], port=0, push_interval_s=1.0)
    args.update(kw)
    with pytest.raises(ValueError):
        await serve("x", Capabilities(), **args)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["http://a:abc", "http://a:0", "http://a:99999", "http://a:"])
async def test_origin_com_porta_invalida_recusada(bad):
    from engine.ui.ws_server import serve, Capabilities
    with pytest.raises(ValueError):
        await serve("x", Capabilities(), origins=[bad], port=0)


@pytest.mark.asyncio
async def test_log_da_lib_sem_traceback_nem_origin(tmp_path, caplog):
    import logging
    from websockets.asyncio.client import connect as ws_connect
    from engine.ui.ws_server import serve, Capabilities
    path = str(tmp_path / 'lg.sqlite')
    connect(path).close()
    server = await serve(path, Capabilities(), origins=["http://127.0.0.1:8788"], port=0)
    port = server.sockets[0].getsockname()[1]
    caplog.set_level(logging.DEBUG)
    try:
        with pytest.raises(Exception):
            async with ws_connect(f"ws://127.0.0.1:{port}/omni", origin="http://evil-marker.example"):
                pass
        await asyncio.sleep(0.1)
    finally:
        server.close()
        await server.wait_closed()
    # so logs do lado servidor (o cliente do teste loga o proprio handshake)
    text = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("websockets.client"))
    assert "evil-marker" not in text and "Traceback" not in text
    assert not any(r.exc_info for r in caplog.records if not r.name.startswith("websockets.client"))


def test_serve_provisao_arquivo_0600_sem_token_no_stdout_e_apagado(tmp_path):
    import os, signal, stat, subprocess, sys, time
    py = sys.executable
    # preserva o PYTHONPATH herdado (dependencias isoladas) e acrescenta o repo
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([os.getcwd()] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else []))
    p_ = subprocess.Popen([py, "-m", "engine.ui.homologacao", "--serve", "--i-am-in-a-disposable-sandbox"],
                          stdout=subprocess.PIPE, stderr=None, text=True, env=env)  # stderr herdado: nao engolir
    try:
        lines = [p_.stdout.readline(), p_.stdout.readline()]
        out = "".join(lines)
        prov = lines[1].split(": ", 1)[1].strip()
        body = json.loads(open(prov).read())
        assert stat.S_IMODE(os.stat(prov).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(os.path.dirname(prov)).st_mode) == 0o700
        assert "token_escrita" not in body and body["token_leitura"]
        assert body["token_leitura"] not in out and "TOKEN" not in out
        assert not prov.startswith(os.getcwd())
    finally:
        p_.send_signal(signal.SIGINT)
        p_.wait(timeout=10)
    assert not os.path.exists(prov)


def test_peek_cmd_so_nome_seguro():
    mk = lambda d: json.dumps({"topic": "command", "data": d})
    assert p.peek_cmd(mk({"cmd": "parar_tudo"})) == "parar_tudo"
    assert p.peek_cmd(mk({"cmd": "config.set", "valor": "SEGREDO"})) == "config.set"
    for known in ("parar_tudo", "operar", "config.set", "config.testar_conexao"):
        assert p.peek_cmd(mk({"cmd": known})) == known
    assert p.peek_cmd(json.dumps({"topic": "outro", "data": {"cmd": "parar_tudo"}})) is None  # exige topic=command
    assert p.peek_cmd(json.dumps({"data": {"cmd": "parar_tudo"}})) is None
    for cred in ("sk3f9a8b7c6d5e4f3a2b1c0d9e8f7a6b", "SYNTHCRED123", "config.salvar_chave", "set_mode"):
        assert p.peek_cmd(mk({"cmd": cred})) is None  # credencial-like ou comando fora da allowlist
    for bad in (mk({"cmd": ["x"]}), mk({"cmd": "a b"}), mk({"cmd": "x" * 50}), mk({"cmd": "<script>"}), "nao json", b"x" * 5000, "[]"):
        assert p.peek_cmd(bad) is None


@pytest.mark.asyncio
async def test_recusa_ro_ecoa_cmd_correlacionavel(tmp_path):
    from websockets.asyncio.client import connect as ws_connect
    from engine.ui.ws_server import serve, Capabilities
    path = str(tmp_path / 'e.sqlite')
    connect(path).close()
    caps = Capabilities()
    server = await serve(path, caps, origins=["http://localhost:1"], port=0, push_interval_s=60)
    port = server.sockets[0].getsockname()[1]
    try:
        async with ws_connect(f"ws://127.0.0.1:{port}/omni", origin="http://localhost:1") as c:
            await _auth(c, caps.read)
            await c.recv()
            await c.send(json.dumps({"topic": "command", "data": {"cmd": "config.set", "path": "alerta_queda_whatsapp", "valor": True}}))
            r = json.loads(await c.recv())
            assert r["data"]["cmd"] == "config.set" and r["data"]["erro"] == "sem_permissao_de_escrita" and r["data"]["ok"] is False
    finally:
        server.close()
        await server.wait_closed()
@pytest.mark.parametrize("sig_name", ["SIGINT", "SIGTERM"])
def test_serve_encerra_gracioso_com_sigint_herdado_ignorado(tmp_path, sig_name):
    """Regressao (dev A 10/11): o serve DEVE encerrar graciosamente mesmo com
    SIGINT herdado como SIG_IGN (nohup, CI, daemon, subprocesso de teste).

    Filho wrapper marca SIGINT=SIG_IGN ANTES do exec (disposicao ignorada
    sobrevive ao exec — simula o ambiente do bug original). Pai verifica a
    provisao (0600), envia o sinal parametrizado, EXIGE exit rc=0 e remocao
    da provisao com deadline, e mata/reapa no finally. Antes do fix de
    handlers explicitos, o SIGINT era engolido e este teste estourava o
    deadline (TimeoutExpired).
    """
    import os, signal, subprocess, sys, stat
    py = sys.executable
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([os.getcwd()] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else []))
    wrapper = (
        "import signal, os, sys;"
        "signal.signal(signal.SIGINT, signal.SIG_IGN);"
        "os.execvp(sys.executable, [sys.executable, '-m', 'engine.ui.homologacao',"
        " '--serve', '--i-am-in-a-disposable-sandbox'])"
    )
    p_ = subprocess.Popen([py, "-c", wrapper], stdout=subprocess.PIPE, stderr=None, text=True, env=env)
    prov = None
    try:
        lines = [p_.stdout.readline(), p_.stdout.readline()]
        prov = lines[1].split(": ", 1)[1].strip()
        assert os.path.exists(prov), f"provisao nao encontrada: {lines}"
        assert stat.S_IMODE(os.stat(prov).st_mode) == 0o600
        p_.send_signal(getattr(signal, sig_name))
        rc = p_.wait(timeout=15)  # deadline: encerramento gracioso tem prazo
        assert rc == 0, f"serve deveria sair rc=0 com {sig_name} herdando SIG_IGN; rc={rc}"
        assert not os.path.exists(prov), "provisao deveria ser apagada no encerramento gracioso"
    finally:
        if p_.poll() is None:
            p_.kill()
            p_.wait(timeout=10)  # kill/reap: nao sobra processo
