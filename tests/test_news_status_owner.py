import json
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

from engine.jobs import news_runtime as nr
from engine.jobs import rss_recovery as rr
from engine.ops import durable_json as dj

REPO = Path(__file__).resolve().parents[1]


def mk(tmp_path, **k):
    return nr.NewsRuntime(tmp_path / "n.db", tmp_path / "status.json", **k)


def status(tmp_path):
    return json.loads((tmp_path / "status.json").read_text())


def test_second_runtime_same_status_is_refused_until_close(tmp_path):
    a = mk(tmp_path)
    with pytest.raises(dj.StatusOwnerBusy):
        mk(tmp_path)
    a.close()
    b = mk(tmp_path)
    b.close()


def test_second_process_is_refused(tmp_path):
    a = mk(tmp_path)
    code = f"""
        from engine.jobs import news_runtime as nr
        from engine.ops import durable_json as dj
        try:
            nr.NewsRuntime({str(tmp_path / 'n.db')!r}, {str(tmp_path / 'status.json')!r})
        except dj.StatusOwnerBusy:
            raise SystemExit(7)
    """
    e = dict(os.environ, PYTHONPATH=str(REPO))
    assert subprocess.run([sys.executable, "-c", textwrap.dedent(code)], env=e,
                          cwd=str(REPO), timeout=60).returncode == 7
    a.close()


def test_owner_released_when_process_dies(tmp_path):
    code = f"""
        import os
        from engine.jobs import news_runtime as nr
        nr.NewsRuntime({str(tmp_path / 'n.db')!r}, {str(tmp_path / 'status.json')!r})
        os._exit(9)
    """
    e = dict(os.environ, PYTHONPATH=str(REPO))
    assert subprocess.run([sys.executable, "-c", textwrap.dedent(code)], env=e,
                          cwd=str(REPO), timeout=60).returncode == 9
    mk(tmp_path).close()


def test_failed_setup_releases_owner(tmp_path):
    (tmp_path / "status.json").write_text("{")
    with pytest.raises(ValueError):
        mk(tmp_path)
    (tmp_path / "status.json").write_text(json.dumps({"sources": {}}))
    mk(tmp_path).close()


def test_report_does_not_overwrite_recovery_unlatch_count(tmp_path):
    r = mk(tmp_path)
    sid = next(iter(r.state))
    r.state[sid]["status"] = "latched_TimeoutError"
    r.report()
    acts = rr.unlatch_transient(tmp_path / "n.db", tmp_path / "status.json", now=1000)
    assert acts[sid] == "retry_pending"
    on_disk = status(tmp_path)
    assert on_disk["sources"][sid]["unlatch_count"] == 1
    r.report()                                     # runtime ainda vivo com latch em memória
    after = status(tmp_path)
    assert after["sources"][sid]["unlatch_count"] == 1
    assert after["sources"][sid]["status"] == "recovered_retry_pending"
    assert r.state[sid]["status"] == "recovered_retry_pending"   # adotou o destrave
    assert after["recovery_unlatch_at"] == 1000                  # chave de terceiros preservada
    r.close()


def test_report_keeps_latch_written_by_someone_else(tmp_path):
    r = mk(tmp_path)
    sid = next(iter(r.state))
    r.report()
    d = status(tmp_path)
    d["sources"][sid]["status"] = "latched_http_403"
    (tmp_path / "status.json").write_text(json.dumps(d))
    r.report()
    assert status(tmp_path)["sources"][sid]["status"] == "latched_http_403"
    assert r.state[sid]["status"] == "latched_http_403"
    r.close()


def test_report_refuses_to_overwrite_invalid_disk_status(tmp_path):
    r = mk(tmp_path)
    r.report()
    (tmp_path / "status.json").write_text("{corrompido")
    with pytest.raises(ValueError, match="operator review"):
        r.report()
    assert (tmp_path / "status.json").read_text() == "{corrompido"
    r.close()


def test_recover_does_nothing_while_owner_alive_and_works_after(tmp_path):
    r = mk(tmp_path)
    sid = next(iter(r.state))
    r.state[sid]["status"] = "latched_TimeoutError"
    r.report()
    out = rr.recover(db_path=tmp_path / "n.db", status_path=tmp_path / "status.json", now=5000)
    assert out["ready"] is False and out["previous_status"] == "owner_active"
    assert status(tmp_path)["sources"][sid]["status"] == "latched_TimeoutError"
    r.close()
    out = rr.recover(db_path=tmp_path / "n.db", status_path=tmp_path / "status.json", now=5000)
    assert out["ready"] is True and out["unlatched"][sid] == "retry_pending"
    mk(tmp_path).close()                      # recover soltou a posse


def test_rss_recovery_write_is_durable_no_fixed_tmp(tmp_path):
    r = mk(tmp_path)
    sid = next(iter(r.state))
    r.state[sid]["status"] = "latched_deadline"
    r.report()
    r.close()
    rr.unlatch_transient(tmp_path / "n.db", tmp_path / "status.json", now=10)
    assert not (tmp_path / "status.tmp").exists()
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(dj.TMP_SUFFIX)]


def test_concurrent_report_and_unlatch_never_lose_count_or_corrupt(tmp_path):
    r = mk(tmp_path)
    sid = next(iter(r.state))
    r.state[sid]["status"] = "latched_TimeoutError"
    r.report()
    bad, counts = [], []
    stop = []

    def reader():
        while not stop:
            try:
                counts.append(json.loads((tmp_path / "status.json").read_text())["sources"][sid].get("unlatch_count", 0))
            except ValueError:
                bad.append(1)

    errors = []
    pronto = []                              # 3+ destraves observados

    def recoverer():
        # v22x4 (flake sob -n auto): condicao de parada por PROGRESSO
        # (3 destraves reais), nao por contagem fixa de iteracoes -
        # com os nucleos saturados pelo xdist o agendamento dos
        # threads varia e 80 iteracoes nao garantiam 3 destraves.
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

    destraves = []
    th = threading.Thread(target=recoverer)
    rt = threading.Thread(target=reader)
    rt.start()
    th.start()
    i = 0
    while len(destraves) < 3 and i < 5000:   # reporter no thread principal (sqlite)
        r.report()
        if r.state[sid]["status"].startswith("recovered"):
            r.state[sid]["status"] = "latched_TimeoutError"   # nova falha transitória
        i += 1
    pronto.append(1)
    th.join()
    stop.append(1)
    rt.join()
    assert not errors
    assert not bad
    assert counts == sorted(counts)          # unlatch_count nunca regride
    assert len(destraves) >= 3               # houve destraves de verdade
    r.close()
