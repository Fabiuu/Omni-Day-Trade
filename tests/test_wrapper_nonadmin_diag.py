"""O marcador do wrapper nonadmin ganha token_diag (so diagnostico); a decisao
continua IsUserAnAdmin. Fora do Windows token_diag e None."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

W = Path("ops/host/runner-wrapper-nonadmin.py")


def test_diag_none_fora_do_windows():
    spec = importlib.util.spec_from_file_location("wrap_nonadmin", W)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    if os.name != "nt":
        assert m.diag_privilegio() is None
    else:
        d = m.diag_privilegio()
        assert d is None or (isinstance(d["elevated"], bool) and d["tipo"] in (1, 2, 3))


def test_marcador_tem_token_diag_e_decisao_igual(tmp_path):
    rpc = tmp_path / "rpc"
    env = dict(os.environ, ODT_RPC_DIR=str(rpc))
    p = subprocess.run([sys.executable, str(W), "--log", str(tmp_path / "l.log")],
                       capture_output=True, text=True, env=env, timeout=60)
    assert "RUNNER_SOURCE_REQUIRED" in p.stderr or "RUNNER_MUST_NOT_BE_ADMIN" in p.stderr
    dados = json.loads(next(rpc.glob("runner-privilege-*.json")).read_text())
    assert "token_diag" in dados and "runner_is_admin" in dados
    if os.name != "nt":
        assert dados["token_diag"] is None and dados["runner_is_admin"] is False
