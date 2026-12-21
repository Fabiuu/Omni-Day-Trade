"""Homologacao OFFLINE do servidor WS da UI. Loopback 127.0.0.1, DB descartavel,
sem Deriv, sem rede externa, sem segredo em arquivo/log/repo.

  python -m engine.ui.homologacao --check
      Sobe o servidor num banco temporario, roda o checklist de contrato com um
      cliente Python e imprime OK/FALHA por item (sem imprimir token).
  python -m engine.ui.homologacao --serve --origin http://127.0.0.1:8788 --i-am-in-a-disposable-sandbox [--allow-write]
      Sobe o servidor para a UI da G em MAQUINA DESCARTAVEL. Imprime SO url/porta/status
      e o caminho do arquivo de provisao (0600, em diretorio temporario 0700 fora do repo,
      apagado ao encerrar). Tokens nunca vao para stdout/log. Leitura por padrao;
      --allow-write inclui o token de escrita (so para teste de mutacao da fixture).
Nao e provisao de producao: instalador/UI/PC real seguem bloqueados.
"""
from __future__ import annotations
import argparse
import asyncio
import json
import os
import re
import signal
import sqlite3
import sys
import tempfile
from engine.storage.db import connect
from engine.ui import ws_server as w
from engine.ui.ws_adapter import WsServerAdapter

ORIGIN_DEFAULT = "http://127.0.0.1:8788"
_SECRET_RE = re.compile(r"(token|secret|senha|password|api[_-]?key)", re.I)


async def _recv(c, t=3):
    return json.loads(await asyncio.wait_for(c.recv(), t))


def _seed_history(path):
    c = sqlite3.connect(path)
    c.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',1,'trend','{}')")
    sid = c.execute("SELECT max(id) FROM signals").fetchone()[0]
    c.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,'CALL',1.9,60,1,0.5,'[]')", (sid,))
    did = c.execute("SELECT max(id) FROM decisions").fetchone()[0]
    c.execute("INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,7,0.5,1,60,'won')", (did,))
    c.commit()
    c.close()


def _state(path):
    c = sqlite3.connect(path)
    try:
        return c.execute("SELECT key,value FROM engine_state ORDER BY key").fetchall()
    finally:
        c.close()


async def _checklist(origin: str):
    from websockets.asyncio.client import connect as wc
    from websockets.exceptions import ConnectionClosed, InvalidStatus
    results = []
    def chk(name, cond):
        results.append((name, bool(cond)))
    with tempfile.TemporaryDirectory(prefix="omni-homolog-") as d:
        path = os.path.join(d, "h.sqlite")
        connect(path).close()
        _seed_history(path)
        caps = w.Capabilities()
        # Consumidor real do WsServerAdapter (frente 3 lote 3): a
        # homologacao sobe/para o servidor pelo adapter do Lifecycle,
        # nao por serve()/close() soltos.
        adapter = WsServerAdapter(path, caps, origins=[origin], port=0,
                                  push_interval_s=0.1)
        await adapter.start()
        srv = adapter.server
        try:
            host, port = srv.sockets[0].getsockname()[:2]
            url = f"ws://127.0.0.1:{port}/omni"
            chk("bind so em 127.0.0.1", host == "127.0.0.1")
            # Origin errado: recusa HTTP 403 no handshake (nenhum frame)
            try:
                async with wc(url, origin="http://evil.example") as c:
                    chk("origin errado recusado (HTTP 403)", False)
            except InvalidStatus as e:
                chk("origin errado recusado (HTTP 403)", e.response.status_code == 403)
            except Exception:
                chk("origin errado recusado (HTTP 403)", False)
            # Token errado: close 1008 e nenhum snapshot
            async with wc(url, origin=origin) as c:
                await c.send(json.dumps({"topic": "auth", "data": {"token": "errado"}}))
                try:
                    m = await _recv(c)
                    chk("token errado: close 1008 sem snapshot", False)
                except ConnectionClosed as e:
                    chk("token errado: close 1008 sem snapshot", e.rcvd is not None and e.rcvd.code == 1008)
                except Exception:
                    chk("token errado: close 1008 sem snapshot", False)
            async with wc(url, origin=origin) as c:
                await c.send(json.dumps({"topic": "auth", "data": {"token": caps.write}}))
                snap = await _recv(c)
                chk("snapshot e o 1o frame", snap["topic"] == "state.snapshot")
                chk("envelope: simulated/session_id/seq", snap.get("simulated") is False and snap.get("session_id") and snap.get("seq") == 1)
                chk("snapshot: data={topico:payload}, absent e meta no envelope", isinstance(snap["data"], dict) and "absent" in snap and "meta" in snap)
                chk("meta: observed_at null, sampled_at int", all(m["observed_at"] is None and isinstance(m["sampled_at"], int) for m in snap["meta"].values()))
                chk("account: modo e motor_ligado null", snap["data"]["account"]["modo"] is None and snap["data"]["account"]["motor_ligado"] is None)
                items = snap["data"]["trades.history"]["items"]
                chk("trades.history tem itens (teste de pnl nao e vacuo)", len(items) >= 1)
                chk("trades.history: pnl nunca inventado", all(i["pnl"] is None for i in items))
                await c.send(json.dumps({"topic": "command", "data": {"cmd": "parar_tudo"}}))
                seen, seqs = {}, [snap["seq"]]
                for _ in range(10):
                    m = await _recv(c)
                    seqs.append(m["seq"])
                    seen.setdefault(m["topic"], m)
                    if {"command.result", "state.patch", "state.heartbeat"} <= set(seen):
                        break
                chk("seq estritamente crescente", all(b > a for a, b in zip(seqs, seqs[1:])))
                cr = seen.get("command.result", {}).get("data", {})
                chk("parar_tudo: ok=false, pendente_nao_integrado, recebido", cr.get("ok") is False and cr.get("estado") == "pendente_nao_integrado" and cr.get("recebido") is True)
                hb = seen.get("state.heartbeat", {}).get("data", {})
                chk("heartbeat: topics{nome:sampled_at} e absent", isinstance(hb.get("topics"), dict) and "absent" in hb)
                async def cmd_result(cmd):
                    await c.send(json.dumps({"topic": "command", "data": cmd}))
                    r = await _recv(c)
                    while r["topic"] != "command.result":
                        r = await _recv(c)
                    return r["data"]
                r = await cmd_result({"cmd": "config.set", "path": "alerta_queda_whatsapp", "valor": True})
                chk("config.set permitido: pendente_nao_integrado e persistido", r["ok"] is False and r["estado"] == "pendente_nao_integrado" and dict(_state(path)).get("ui.alerta_queda_whatsapp") == "1")
                r = await cmd_result({"cmd": "config.set", "path": "backup.retencao_meses", "valor": 12})
                chk("config.set fora da allowlist recusado", r["erro"] == "config_nao_permitida")
                for cmd in ({"cmd": "operar", "ativo": "R_100", "direcao": "CALL", "expiracao_s": 60, "valor": 1},
                            {"cmd": "config.testar_conexao", "alvo": "deriv"},
                            {"cmd": "config.salvar_chave", "alvo": "zep", "chave": "X"},
                            {"cmd": "set_mode", "modo": "REAL"}):
                    r = await cmd_result(cmd)
                    chk(f"{cmd['cmd']} nunca ok=true", r["ok"] is False)
                blob = json.dumps(snap)
                chk("sem chave de segredo no snapshot", not _SECRET_RE.search(blob))
                chk("sem 'datalore'/TimesFM/MiroFish no snapshot", not re.search(r"datalore|timesfm|mirofish", blob, re.I))
            # reconexao: sessao nova, seq recomeca, snapshot completo de novo
            async with wc(url, origin=origin) as c2:
                await c2.send(json.dumps({"topic": "auth", "data": {"token": caps.read}}))
                s2 = await _recv(c2)
                chk("reconexao: novo session_id, seq=1, snapshot completo", s2["topic"] == "state.snapshot" and s2["seq"] == 1 and s2["session_id"] != snap["session_id"])
                before = _state(path)
                await c2.send(json.dumps({"topic": "command", "data": {"cmd": "config.set", "path": "alerta_queda_whatsapp", "valor": False}}))
                r = await _recv(c2)
                while r["topic"] != "command.result":
                    r = await _recv(c2)
                chk("token de leitura nao escreve (erro + DB identico antes/depois)", r["data"]["erro"] == "sem_permissao_de_escrita" and _state(path) == before)
            orig = w._snapshot_sync
            n = {"i": 0}
            def boom(db, *_a):
                n["i"] += 1
                if n["i"] > 1:
                    raise RuntimeError("falha_sintetica")
                return orig(db)
            w._snapshot_sync = boom
            try:
                async with wc(url, origin=origin) as c:
                    await c.send(json.dumps({"topic": "auth", "data": {"token": caps.read}}))
                    await _recv(c)
                    un = None
                    for _ in range(10):
                        m = await _recv(c)
                        if m["topic"] == "state.unavailable":
                            un = m
                            break
                    chk("pusher falho: state.unavailable com topics[]", un is not None and isinstance(un["data"].get("topics"), list))
                    try:
                        await _recv(c)
                        chk("pusher falho: fecha 1011", False)
                    except ConnectionClosed as e:
                        chk("pusher falho: fecha 1011", e.rcvd is not None and e.rcvd.code == 1011)
            finally:
                w._snapshot_sync = orig
        finally:
            await adapter.stop()
            chk("adapter confirma parada (stopped)", adapter.stopped())
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--origin", default=ORIGIN_DEFAULT)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--i-am-in-a-disposable-sandbox", action="store_true")
    ap.add_argument("--allow-write", action="store_true")
    a = ap.parse_args(argv)
    if a.check:
        res = asyncio.run(_checklist(a.origin))
        for name, ok in res:
            print(("OK    " if ok else "FALHA ") + name)
        bad = [n for n, ok in res if not ok]
        print(f"{len(res) - len(bad)}/{len(res)} itens ok")
        return 1 if bad else 0
    if a.serve:
        if not a.i_am_in_a_disposable_sandbox:
            print("recusado: --serve exige --i-am-in-a-disposable-sandbox (nao e provisao de producao)", file=sys.stderr)
            return 2
        async def run():
            # tudo em diretorio temporario 0700 (apagado no finally, mesmo em cancel)
            with tempfile.TemporaryDirectory(prefix="omni-homolog-") as d:
                os.chmod(d, 0o700)
                path = os.path.join(d, "h.sqlite")
                connect(path).close()
                caps = w.Capabilities()
                adapter = WsServerAdapter(path, caps, origins=[a.origin],
                                          port=a.port, push_interval_s=1.0)
                await adapter.start()
                try:
                    port = adapter.port
                    prov = os.path.join(d, "provisao.json")
                    body = {"url": f"ws://127.0.0.1:{port}/omni", "origin": a.origin, "token_leitura": caps.read}
                    if a.allow_write:
                        body["token_escrita"] = caps.write
                    fd = os.open(prov, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w") as fh:
                        json.dump(body, fh)
                    # dev A 10/11: handlers EXPLICITOS de SIGINT/SIGTERM
                    # instalados ANTES de anunciar prontidao. Processo lancado
                    # em background sem job control (nohup, subprocesso de
                    # teste, daemon) herda SIGINT=SIG_IGN do shell — sem handler
                    # proprio, o encerramento gracioso (fechar server e apagar
                    # provisao) nunca rodava. Instalar sobrepoe a herdada.
                    stop = asyncio.Event()
                    loop = asyncio.get_running_loop()
                    for _sig in (signal.SIGINT, signal.SIGTERM):
                        try:
                            loop.add_signal_handler(_sig, stop.set)
                        except (NotImplementedError, RuntimeError, ValueError):
                            signal.signal(_sig, lambda *_: loop.call_soon_threadsafe(stop.set))
                    print(f"servidor no ar: ws://127.0.0.1:{port}/omni origin={a.origin} modo={'leitura+escrita' if a.allow_write else 'leitura'}")
                    print(f"arquivo de provisao (0600, apagado ao encerrar): {prov}", flush=True)
                    await stop.wait()
                finally:
                    await adapter.stop()
        try:
            asyncio.run(run())
        except KeyboardInterrupt:
            pass
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
