"""R24: newline fixo nas escritas de log/fila + contagem FISICA de bytes.

Cobertura (bytes e limites, spec Dev A 14/11 16:19):
 1. enqueue escreve LF puro (newline="\n": \n nunca vira \r\n);
 2. ack reescreve LF puro e preserva os envelopes restantes;
 3. legado CRLF sob o limite: leitura aceita e arquivo fica INTOCAVEL
    (sem migracao destrutiva);
 4. _read_all conta bytes FISICOS (newline="": sem traducao universal) -
    arquivo CRLF cujo tamanho normalizado caberia e cujo fisico nao cabe
    e rejeitado (acima_limite_bytes), consistente com o st_size do
    enqueue; original permanece intacto apos a rejeicao;
 5. enqueue no limite fisico exato: cabe 1 linha, recusa a 2a, sem
    escrita parcial;
 6. erros.log (odt_logger) escreve LF puro.

Offline, stdlib. Uso: python3 tests/probe_newline_r24.py [repo_root]
Exit 0 com todos PASS; 1 se qualquer FAIL.

Reproducao da suite do logger (unittest, SEM mover arquivos):
    PYTHONPATH=engine/bridge python3 tests/test_odt_logger.py
"""
import json
import os
import pathlib
import sys
import tempfile

root = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
sys.path.insert(0, root)
os.environ["ODT_HOME"] = tempfile.mkdtemp(prefix="r24-home-")

from engine.bridge import pc_cloud_bridge as b  # noqa: E402
from engine.bridge import odt_logger as L  # noqa: E402

fails = []
total = [0]


def check(nome, cond):
    total[0] += 1
    print(("PASS " if cond else "FAIL ") + nome)
    if not cond:
        fails.append(nome)


def nova_fila():
    return b.LocalQueue(tempfile.mkdtemp(prefix="r24-q-"))


# 1. enqueue: bytes LF puros
q = nova_fila()
q.enqueue({"id": "a", "x": 1})
q.enqueue({"id": "b", "x": 2})
data = q.path.read_bytes()
check("enqueue escreve LF puro (sem CR, termina em LF)",
      b"\r" not in data and data.endswith(b"\n"))

# 2. ack: reescrita LF pura, restante intacto
q.ack(["a"])
data2 = q.path.read_bytes()
resto = [e["id"] for e in q.pending()]
check("ack reescreve LF puro e preserva o restante",
      b"\r" not in data2 and resto == ["b"])

# 3. legado CRLF sob o limite: leitura aceita, arquivo intoctavel
q3 = nova_fila()
linha_crlf = (json.dumps({"id": "leg", "v": "ç"}, ensure_ascii=False) + "\r\n").encode("utf-8")
q3.path.write_bytes(linha_crlf * 2)
antes = q3.path.read_bytes()
envs = q3.pending()
check("legado CRLF sob limite: le os envelopes",
      [e["id"] for e in envs] == ["leg", "leg"])
check("legado CRLF: leitura NAO reescreve o arquivo",
      q3.path.read_bytes() == antes)

# 4. contagem FISICA: \r conta byte (consistente com st_size do enqueue)
fisico = len(antes)
normalizado = fisico - 2  # 2 quebras CRLF perderiam 1 byte cada na traducao
b.MAX_QUEUE_FILE_BYTES = fisico - 1  # normalizado caberia; fisico nao
assert normalizado <= b.MAX_QUEUE_FILE_BYTES < fisico
try:
    q3.pending()
    ok = False
except ValueError as e:
    ok = "limite" in str(e)
check("_read_all conta byte fisico do CRLF (rejeita; antes passava)", ok)
check("arquivo legado intacto apos rejeicao por limite",
      q3.path.read_bytes() == antes)

# 5. enqueue no limite fisico exato: cabe 1, recusa 2a sem escrita parcial
q5 = nova_fila()
e5 = {"id": "p"}
l5 = (json.dumps(e5, ensure_ascii=False) + "\n").encode("utf-8")
b.MAX_QUEUE_FILE_BYTES = len(l5)
q5.enqueue(e5)
try:
    q5.enqueue({"id": "q"})
    ok = False
except ValueError as e:
    ok = "limite" in str(e)
check("enqueue: limite fisico exato (cabe 1, recusa a 2a)", ok)
check("enqueue recusado nao escreve nada (fail-closed)",
      q5.path.read_bytes() == l5)

# 5b. idempotente e fisico: re-enqueue do MESMO id nao cresce nem no teto
q5.enqueue(e5)
check("re-enqueue do mesmo id no teto: idempotente, sem crescer",
      q5.path.read_bytes() == l5)

# 6. erros.log LF puro
L.log_erro("autoteste")
jpath = pathlib.Path(os.environ["ODT_HOME"]) / "logs" / "erros.log"
j = jpath.read_bytes()
check("erros.log escreve LF puro (sem CR, termina em LF)",
      b"\r" not in j and j.endswith(b"\n"))

print("R24: %d PASS, %d FAIL" % (total[0] - len(fails), len(fails)))
sys.exit(1 if fails else 0)
