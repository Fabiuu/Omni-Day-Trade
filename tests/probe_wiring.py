# Probe OFFLINE do wiring R19: cada callsite do bridge deve gerar exatamente
# 1 linha em erros.log com causa/detalhe da tabela v5. stdlib only.
import json, os, sqlite3, sys, time
os.environ["ODT_HOME"] = "/tmp/r19/home2"
sys.path.insert(0, "/tmp/r19/tree")
from engine.bridge import contract as C
from engine.bridge import pc_cloud_bridge as B
from engine.bridge import odt_logger as L

KEY = b"k" * 32
NOW = int(time.time())
LOG = "/tmp/r19/home2/logs/erros.log"

def lines():
    if not os.path.exists(LOG): return []
    with open(LOG, encoding="ascii") as f:
        return [l.rstrip("\n").split("\t") for l in f]

falhas = []
def espera(rotulo, causa, detalhe, antes):
    depois = lines()
    novas = depois[antes:]
    ok = (len(novas) == 1 and novas[0][1] == causa
          and (novas[0][2] if len(novas[0]) > 2 else "") == detalhe)
    if not ok: falhas.append((rotulo, causa, detalhe, novas))
    print(("PASS" if ok else "FAIL"), rotulo, "->", causa, detalhe, novas if not ok else "")
    return len(depois)

n = 0
# --- comando_rejeitado (funil _reject) ---
gate = C.CommandGate(KEY, owner="o", device="d", db_path=":memory:",
                     stop_callback=lambda: True)
n = espera("envelope vazio", "comando_rejeitado", "invalid_envelope",
           n if (gate.handle({}) or True) else n)
gate2 = C.CommandGate(KEY, owner="o", device="d", db_path=":memory:",
                      stop_callback=lambda: True)
cmd = C.make_command("STOP_ALL", {}, KEY, owner="o", device="d",
                     expected_version=0, nonce="n1", now=NOW, validity_s=60)
cmd2 = dict(cmd); cmd2["signature"] = "0" * 64
n = espera("assinatura ruim", "comando_rejeitado", "bad_signature",
           n if (gate2.handle(cmd2) or True) else n)
# --- comando_incerto: 3 caminhos ---
g = C.CommandGate(KEY, owner="o", device="d", db_path=":memory:",
                  stop_callback=lambda: False)
c = C.make_command("STOP_ALL", {}, KEY, owner="o", device="d",
                   expected_version=0, nonce="n2", now=NOW, validity_s=60)
n = espera("sem ack local", "comando_incerto", "no_local_ack",
           n if (g.handle(c) or True) else n)
g = C.CommandGate(KEY, owner="o", device="d", db_path=":memory:",
                  stop_callback=lambda: True,
                  status_callback=lambda: {"token": "x"})
c = C.make_command("READ_STATUS", {"a": 1}, KEY, owner="o", device="d",
                   expected_version=0, nonce="n3", now=NOW, validity_s=60)
n = espera("status sujo", "comando_incerto", "status_not_sanitized",
           n if (g.handle(c) or True) else n)
def boom(): raise RuntimeError("x")
g = C.CommandGate(KEY, owner="o", device="d", db_path=":memory:",
                  stop_callback=boom)
c = C.make_command("STOP_ALL", {}, KEY, owner="o", device="d",
                   expected_version=0, nonce="n4", now=NOW, validity_s=60)
n = espera("callback estoura", "comando_incerto", "callback_error",
           n if (g.handle(c) or True) else n)
# --- latch_persistencia ---
class ConnRuim:
    def execute(self, *a): raise sqlite3.Error("quebrado")
def espera_seq(rotulo, pares, antes):
    depois = lines(); novas = depois[antes:]
    got = [(l[1], l[2] if len(l) > 2 else "") for l in novas]
    ok = got == pares
    if not ok: falhas.append((rotulo, pares, got))
    print(("PASS" if ok else "FAIL"), rotulo, got if not ok else "")
    return len(depois)

latch = C.StopLatch()
latch.bind(ConnRuim())  # leitura falha E persist falha: 2 falhas reais = 2 linhas
assert latch.stopped is True  # fail-closed
n = espera_seq("bind com storage ruim",
               [("latch_persistencia", "leitura_restore"),
                ("latch_persistencia", "gravacao")], n)
conn = sqlite3.connect(":memory:")  # sem tabela journal: bind loga leitura
latch = C.StopLatch(); latch.bind(conn); conn.close()
latch.trip()  # _persist falha (conn fechada) -> gravacao; memoria PARA
assert latch.stopped is True
n = espera_seq("bind sem journal + persist c/ conn fechada",
               [("latch_persistencia", "leitura_restore"),
                ("latch_persistencia", "gravacao")], n)
# --- lote_invalido: 4 ---
for args, det in [((-1, [], KEY), "seq_invalida"),
                  ((0, [{}] * 201, KEY), "acima_limite_eventos"),
                  ((0, [{"api_key": "x"}], KEY), "conteudo_proibido")]:
    try:
        C.build_batch(*args, event_ts=NOW, sent_ts=NOW,
                      engine_version="t", config_version=1)
    except ValueError: pass
    n = espera("build_batch", "lote_invalido", det, n)
big = {"dados": "x" * 70000}
try:
    C.build_batch(0, [big], KEY, event_ts=NOW, sent_ts=NOW,
                  engine_version="t", config_version=1)
except ValueError: pass
n = espera("build_batch", "lote_invalido", "acima_limite_bytes", n)
# --- lote_rejeitado_relay: 4 motivos ---
for batch, det in [({}, "invalid_envelope"),
                   ({"v": C.CONTRACT_VERSION, "mode": "REAL"}, "forbidden_content")]:
    n = espera("verify_batch", "lote_rejeitado_relay", det,
               n if (C.verify_batch(batch, KEY, 0) or True) else n)
b = C.build_batch(1, [], KEY, event_ts=NOW, sent_ts=NOW,
                  engine_version="t", config_version=1)
b2 = dict(b); b2["signature"] = "0" * 64
n = espera("verify_batch", "lote_rejeitado_relay", "bad_signature",
           n if (C.verify_batch(b2, KEY, 0) or True) else n)
n = espera("verify_batch", "lote_rejeitado_relay", "out_of_sequence",
           n if (C.verify_batch(b, KEY, 5) or True) else n)
# --- envelope_rejeitado (funil BridgeReceiver._reject) ---
rcv = B.BridgeReceiver(KEY, "/tmp/r19/replay1.db")
n = espera("env nao-dict", "envelope_rejeitado", "invalid_envelope",
           n if (rcv.receive("lixo") or True) else n)
env = B.make_envelope("health_ping", {}, KEY, now=NOW)
e2 = dict(env); e2["signature"] = "0" * 64
n = espera("sig ruim", "envelope_rejeitado", "bad_signature",
           n if (rcv.receive(e2) or True) else n)
e3 = B.make_envelope("health_ping", {}, KEY, now=NOW - 90000, ttl_s=60)
n = espera("expirado", "envelope_rejeitado", "expired",
           n if (rcv.receive(e3) or True) else n)
# duplicate NAO loga
rcv.receive(env); antes = len(lines())
r = rcv.receive(env)
assert r["status"] == "duplicate" and len(lines()) == antes, "duplicate logou!"
print("PASS duplicate nao loga")
# replay_store_full loga via _reject
rcv2 = B.BridgeReceiver(KEY, "/tmp/r19/replay2.db")
B._ReplayStore.MAX_SEEN_IDS, oldmax = 1, None  # patch de probe (declarado)
import importlib; importlib.reload  # no-op
B.MAX_SEEN_IDS_ORIG = None
rcv2.store_admit_patch = True
old_max = B._ReplayStore.__init__  # nao; patch direto no modulo:
B_mod = B
B_mod.MAX_SEEN_IDS = 1
rcv3 = B.BridgeReceiver(KEY, "/tmp/r19/replay3.db")
env_a = B.make_envelope("health_ping", {"i": 1}, KEY, now=NOW)
env_b = B.make_envelope("health_ping", {"i": 2}, KEY, now=NOW)
rcv3.receive(env_a)
n = espera("replay cheio", "envelope_rejeitado", "replay_store_full",
           n if (rcv3.receive(env_b) or True) else n)
B_mod.MAX_SEEN_IDS = 10_000
# --- fila_local ---
root = "/tmp/r19/q1"; os.makedirs(root, exist_ok=True)
q = B.LocalQueue(root)
q.enqueue(env)
with open(q.path, "a", encoding="utf-8") as corrupt:
    corrupt.write("nao-json\n")
try: q.pending()
except ValueError: pass
n = espera("linha corrompida", "fila_local", "linha_corrompida", n)
os.unlink(q.path)
with open(q.path, "w", encoding="utf-8") as f:
    f.write(json.dumps([1, 2]) + "\n")
try: q.pending()
except ValueError: pass
n = espera("linha invalida", "fila_local", "linha_invalida", n)
os.unlink(q.path)
old = B.MAX_QUEUE; B.MAX_QUEUE = 2
q.enqueue(env); q.enqueue(env_a)
try: q.enqueue(env_b)
except ValueError: pass
B.MAX_QUEUE = old
n = espera("fila cheia", "fila_local", "fila_cheia", n)
# falha_escrita: arquivo da fila read-only
os.chmod(q.path, 0o444)
try: q.enqueue(B.make_envelope("health_ping", {"i": 9}, KEY, now=NOW))
except (ValueError, OSError): pass
os.chmod(q.path, 0o600)
n = espera("escrita sem permissao", "fila_local", "falha_escrita", n)
# falha_ack: diretorio read-only na hora do mkstemp
os.chmod(root, 0o555)
try: q.ack([env["id"]])
except OSError: pass
os.chmod(root, 0o755)
n = espera("ack sem permissao", "fila_local", "falha_ack", n)
# symlink no root
os.symlink("/tmp", "/tmp/r19/q_link")
try: B.LocalQueue("/tmp/r19/q_link/sub")
except ValueError: pass
n = espera("symlink no root", "fila_local", "symlink_recusado", n)
# root inexistente
try: B.LocalQueue("/tmp/r19/nao_existe_xyz")
except ValueError: pass
n = espera("root inexistente", "fila_local", "raiz_invalida", n)
# --- heartbeat: clock_invalido + transicoes ---
hb = B.HeartbeatMonitor()
try: hb.beat(float("nan"))
except ValueError: pass
n = espera("clock nan", "heartbeat", "clock_invalido", n)
hb.state(100.0)  # sem beat -> disconnected (1 linha)
n = espera("desconectado", "heartbeat", "desconectado", n)
hb.state(101.0)  # mesmo estado: NAO reloga
assert len(lines()) == n, "disconnected relogou no poll!"
print("PASS disconnected nao reloga no poll")
hb.beat(101.0); hb.state(101.0)  # connected: sem log
hb.state(101.0 + 121.0)  # stale (transicao)
n = espera("stale", "heartbeat", "stale", n)
hb.state(101.0 + 122.0)
assert len(lines()) == n, "stale relogou no poll!"
print("PASS stale nao reloga no poll")
# --- envelope_saida: 5 ---
for fn, det in [
    (lambda: B.make_envelope("health_ping", {}, b"curta", now=NOW), "chave_fraca"),
    (lambda: B.make_envelope("rm_rf", {}, KEY, now=NOW), "comando_fora_escopo"),
    (lambda: B.make_envelope("health_ping", {}, KEY, now=NOW, ttl_s=0), "ttl_invalido"),
    (lambda: B.make_envelope("health_ping", {}, KEY, now=NOW, ttl_s=60,
                             ), None)]:
    pass
try: B.make_envelope("health_ping", {}, b"curta", now=NOW)
except ValueError: pass
n = espera("chave fraca", "envelope_saida", "chave_fraca", n)
try: B.make_envelope("comando_livre", {}, KEY, now=NOW)
except ValueError: pass
n = espera("comando fora", "envelope_saida", "comando_fora_escopo", n)
try: B.make_envelope("health_ping", {}, KEY, now=NOW, ttl_s=0)
except ValueError: pass
n = espera("ttl 0", "envelope_saida", "ttl_invalido", n)
try: B.make_envelope("health_ping", {}, KEY, now=-5)
except ValueError: pass
n = espera("clock negativo (sem detalhe allowlisted)", "envelope_saida", "", n)
try: B.make_envelope("health_ping", {"x": object()}, KEY, now=NOW)
except ValueError: pass
n = espera("payload nao serializavel", "envelope_saida", "payload_invalido", n)
old = B.MAX_PAYLOAD_BYTES; B.MAX_PAYLOAD_BYTES = 10
try: B.make_envelope("health_ping", {"payload_grande": "xxxxxxxxxxxxxxxx"}, KEY, now=NOW)
except ValueError: pass
B.MAX_PAYLOAD_BYTES = old
n = espera("payload acima do limite", "envelope_saida", "payload_invalido", n)

print()
total = len(lines())
print("linhas no log:", total)
# validacao estrutural de TODAS as linhas: ascii, 3 campos, causa na tabela
from engine.bridge.odt_logger import _CAUSAS
for l in lines():
    assert len(l) == 3, l
    assert l[1] in _CAUSAS or l[1] == "causa_invalida", l
    if l[2]: assert l[2] in _CAUSAS.get(l[1], frozenset()), l
print("estrutura do log OK; nenhuma linha fora da tabela")
if falhas:
    print("FALHAS:", len(falhas)); sys.exit(1)
print("PROBE WIRING: TODOS PASS")

# ================= R20: negativos do Dev A =================
import pathlib, unittest.mock as mock
print("--- R20: negativos Dev A ---")
td = "/tmp/r19/qneg"; os.makedirs(td, exist_ok=True)
qn = B.LocalQueue(td)
qn.path.write_bytes(b"\xff\n")
try: qn.pending()
except ValueError: pass
n = espera("neg1 fila UTF-8 invalido", "fila_local", "linha_corrompida", n)
qn.path.unlink()
with mock.patch.object(B.os, "open", side_effect=PermissionError("synthetic lock open")):
    try: qn.enqueue({"id": "x"})
    except PermissionError: pass
n = espera("neg2 enqueue lock EACCES", "fila_local", "falha_escrita", n)
with mock.patch.object(B.os, "open", side_effect=PermissionError("synthetic lock open")):
    try: qn.ack(["x"])
    except PermissionError: pass
n = espera("neg2 ack lock EACCES", "fila_local", "falha_ack", n)
try: B._open_nofollow(pathlib.Path(td), os.O_RDONLY)
except ValueError: pass
n = espera("neg3 diretorio em leitura", "fila_local", "raiz_invalida", n)
g = C.CommandGate(b"A" * 32, owner="o", device="d",
                  db_path="/tmp/r19/gneg.db", stop_callback=lambda: True,
                  clock=lambda: 1000)
cmd = C.make_command("STOP_ALL", {}, b"A" * 32, owner="o", device="d",
                     expected_version=0, nonce="n", now=1000)
g.conn.close()
try: g.handle(cmd)
except Exception: pass
n = espera("neg4 journal fechado no handle", "coletor_runtime", "sqlite_erro", n)
# neg5: dois episodios de stale separados por beat (sem state connected)
hb2 = B.HeartbeatMonitor()
hb2.beat(0); hb2.state(200); hb2.beat(300); hb2.state(500)
depois = lines(); novas = [(l[1], l[2]) for l in depois[n:]]
ok = novas == [("heartbeat", "stale"), ("heartbeat", "stale")]
print(("PASS" if ok else "FAIL"), "neg5 beat reseta episodio stale", novas if not ok else "")
if not ok: falhas.append(("neg5", novas))
n = len(depois)
# leitura com lock EACCES: linha fila_local SEM detalhe (lacuna declarada)
with mock.patch.object(B.os, "open", side_effect=PermissionError("synthetic")):
    try: qn.pending()
    except PermissionError: pass
n = espera("neg-extra pending lock EACCES (sem detalhe)", "fila_local", "", n)
print()
print("R20:", "FALHAS: %d" % len(falhas) if falhas else "TODOS PASS")

# ================= R21: lock-leak do Dev A =================
print("--- R21: lock-leak ---")
os.makedirs("/tmp/r19/qlock", exist_ok=True)
ql = B.LocalQueue("/tmp/r19/qlock")
# (a) flock falha na aquisicao: handle NAO vaza, linha logada, OSError sobe
ctx = B.LocalQueue._locked(ql, "falha_escrita")
with mock.patch.object(B.fcntl, "flock", side_effect=OSError("synthetic flock failure")):
    try: ctx.__enter__()
    except OSError: pass
assert ctx.fh.closed, "handle vazou na aquisicao"
n = espera("r21a flock falhou: fh fechado", "fila_local", "falha_escrita", n)
# (b) unlock falha sem excecao no corpo: fecha, loga, OSError do unlock sobe
ctx = B.LocalQueue._locked(ql, "falha_ack"); ctx.__enter__()
subiu = None
with mock.patch.object(B.fcntl, "flock", side_effect=OSError("synthetic unlock failure")):
    try: ctx.__exit__(None, None, None)
    except OSError as e: subiu = e
assert ctx.fh.closed and subiu is not None
n = espera("r21b unlock falhou: fecha+loga+sobe", "fila_local", "falha_ack", n)
# (c) unlock falha COM excecao no corpo: corpo preservado, unlock logado
ctx = B.LocalQueue._locked(ql, "falha_escrita"); ctx.__enter__()
class ErroCorpo(Exception): pass
with mock.patch.object(B.fcntl, "flock", side_effect=OSError("unlock falhou")):
    r = ctx.__exit__(ErroCorpo, ErroCorpo("corpo"), None)
assert r is None and ctx.fh.closed  # nao suprime; corpo propagaria
n = espera("r21c unlock falhou c/ corpo: loga e preserva", "fila_local", "falha_escrita", n)
print()
print("R21:", "FALHAS" if falhas else "TODOS PASS")

# ================= R22: cleanup nao mascara primaria (Dev A) =================
print("--- R22: close nao mascara primaria ---")
class FH:
    def fileno(self): return 123
    def close(self): raise OSError("close_failure")
# (a) __exit__ com excecao no corpo + unlock falhando + close falhando:
# __exit__ NAO levanta (corpo preservado) e loga unlock + close (2 linhas)
ctx = B.LocalQueue._locked(ql, "falha_ack")
ctx.fh = FH()
body = ValueError("body_original")
with mock.patch.object(B.fcntl, "flock", side_effect=OSError("unlock_original")):
    r = ctx.__exit__(ValueError, body, None)
assert r is None, "__exit__ levantou e mascarou o corpo"
depois = lines(); novas = [(l[1], l[2]) for l in depois[n:]]
ok = novas == [("fila_local", "falha_ack"), ("fila_local", "falha_ack")]
print(("PASS" if ok else "FAIL"), "r22a corpo preservado; unlock+close logados", novas if not ok else "")
if not ok: falhas.append(("r22a", novas))
n = len(depois)
# (b) __enter__ com flock falhando + close falhando: sobe a PRIMARIA
ctx = B.LocalQueue._locked(ql, "falha_escrita")
subiu = None
with mock.patch.object(B.os, "fdopen", return_value=FH()), \
     mock.patch.object(B.fcntl, "flock", side_effect=OSError("acquire_original")):
    try: ctx.__enter__()
    except OSError as e: subiu = e
assert subiu is not None and str(subiu) == "acquire_original", subiu
depois = lines(); novas = [(l[1], l[2]) for l in depois[n:]]
ok = novas == [("fila_local", "falha_escrita"), ("fila_local", "falha_escrita")]
print(("PASS" if ok else "FAIL"), "r22b primaria da aquisicao sobe; close logado", novas if not ok else "")
if not ok: falhas.append(("r22b", novas))
n = len(depois)
# (c) sem primaria nenhuma: erro de close e o que sobe (politica declarada)
ctx = B.LocalQueue._locked(ql, "falha_ack")
ctx.fh = FH()
subiu = None
with mock.patch.object(B.fcntl, "flock", side_effect=None) as m:
    m.return_value = None
    try: ctx.__exit__(None, None, None)
    except OSError as e: subiu = e
assert subiu is not None and str(subiu) == "close_failure", subiu
n = espera("r22c sem primaria: close sobe e loga", "fila_local", "falha_ack", n)
print()
print("R22:", "FALHAS" if falhas else "TODOS PASS")
sys.exit(1 if falhas else 0)
