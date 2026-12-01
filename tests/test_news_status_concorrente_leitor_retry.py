"""Mesma propriedade do test_concurrent_report_and_unlatch (teste antigo intocado),
mas o LEITOR usa read_text_com_retry (o do produto). No Windows o leitor do
teste antigo morre no 1o PermissionError (troca atomica) e deixa de cobrir a
monotonia de unlatch_count; aqui o leitor sobrevive e a cobertura e inteira.
Exige: leitor viveu ate o fim, 0 JSON corrompido, contagens nao regridem, >=3 destraves."""
import json
import time
import threading
from engine.jobs import news_runtime as nr
from engine.jobs import rss_recovery as rr
from engine.ops.durable_json import read_text_com_retry


def test_concorrente_leitor_com_retry_cobertura_inteira(tmp_path):
    r = nr.NewsRuntime(tmp_path / "n.db", tmp_path / "status.json")
    sid = next(iter(r.state))
    r.state[sid]["status"] = "latched_TimeoutError"
    r.report()
    bad, counts, leitor_erros = [], [], []
    stop, pronto, destraves, errors = [], [], [], []

    def reader():
        try:
            while not stop:
                try:
                    raw = read_text_com_retry(tmp_path / "status.json")
                    counts.append(json.loads(raw)["sources"][sid].get("unlatch_count", 0))
                except ValueError:
                    bad.append(1)
                time.sleep(0.001)  # leitor realista, nao laco apertado (starvation do replace no Windows)
        except Exception as exc:          # noqa: BLE001
            leitor_erros.append(repr(exc))

    def recoverer():
        try:
            i = 0
            while not pronto and i < 5000:
                acts = rr.unlatch_transient(tmp_path / "n.db", tmp_path / "status.json",
                                            now=100 + i, max_unlatch=100)
                if acts.get(sid) == "retry_pending":
                    destraves.append(1)
                i += 1
        except Exception as exc:          # noqa: BLE001
            errors.append(exc)

    th = threading.Thread(target=recoverer)
    rt = threading.Thread(target=reader)
    rt.start()
    th.start()
    i = 0
    while len(destraves) < 3 and i < 5000:
        r.report()
        if r.state[sid]["status"].startswith("recovered"):
            r.state[sid]["status"] = "latched_TimeoutError"
        i += 1
    pronto.append(1)
    th.join()
    stop.append(1)
    rt.join()
    assert not errors
    assert not leitor_erros               # o leitor NAO morreu
    assert not bad
    assert counts and counts == sorted(counts)
    assert len(destraves) >= 3
    r.close()
