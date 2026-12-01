"""Pacote 6: ODT_WARMING_UP_ESTADO e so log; OFF = igual ao e2843b59."""
import subprocess
import sys
from pathlib import Path


def _env_min(tmp_path):
    """Env minimo portavel: POSIX (PATH+HOME) ou Windows (SystemRoot, PATH, perfil temp)."""
    import os
    if os.name == 'nt':
        env = {k: os.environ[k] for k in ('SystemRoot', 'SYSTEMROOT', 'PATH', 'PATHEXT', 'COMSPEC') if k in os.environ}
        env.update(USERPROFILE=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path), HOME=str(tmp_path))
        return env
    return {'PATH': '/usr/bin:/bin', 'HOME': str(tmp_path)}

ROOT = Path(__file__).resolve().parents[1]


class _Batch:
    def __init__(self, n):
        self.closed = [object()] * n


class _Feed:
    def __init__(self, n):
        self.n = n

    def snapshot(self, a, m):
        return {'candle_batch': _Batch(self.n)}


def test_estado_n_sobre_50_enquanto_aquece():
    from engine.ops import warming_up as w
    assert w.estado(_Feed(4), 'frxEURUSD', 0, 0) == {'frxEURUSD': '4/50'}
    assert w.estado(_Feed(49), 'frxEURUSD', 0, 0) == {'frxEURUSD': '49/50'}
    assert w.estado(_Feed(50), 'frxEURUSD', 0, 0) == {}
    assert w.estado(_Feed(100), 'frxEURUSD', 0, 0) == {}


def test_erro_vira_contador_e_estado_vazio():
    from engine.ops import warming_up as w
    antes = w.FALHAS
    assert w.estado(None, 'x', 0, 0) == {}
    assert w.FALHAS == antes + 1


def test_flag_literal_no_runner_e_nao_toca_reason_code_nem_abstencao():
    from engine.ops import warming_up as w
    src = (ROOT / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert "os.environ.get('%s') == '1'" % w.FLAG in src
    from engine.agents import directional_contract as dc
    assert 'warming_up' not in dc.ABSTAIN_CODES
    assert 'warming_up' not in dc.ABSENCE


def test_off_nao_importa_o_modulo(tmp_path):
    prog = ("import sys\nsys.path.insert(0,%r)\n"
            "import scripts.aceite_1_live_demo\n"
            "print('engine.ops.warming_up' in sys.modules)\n" % str(ROOT))
    r = subprocess.run([sys.executable, '-B', '-c', prog],
                       env=_env_min(tmp_path),
                       capture_output=True, text=True, cwd=str(tmp_path))
    assert r.returncode == 0, (r.stderr or '')[-300:]
    assert r.stdout.strip().splitlines()[-1] == 'False'


def test_status_do_relay_ganha_warming_up_so_quando_o_log_tem(tmp_path):
    import json
    from engine.application import forex_demo_relay as R
    import inspect
    sig = inspect.signature(R.montar_status)
    assert 'work_root' in sig.parameters
    linha = {'symbol': 'frxEURUSD', 'votes': {'favor': {'action': None}},
             'warming_up': {'frxEURUSD': '4/50', 'x': 'lixo'}}
    (tmp_path / 'cycle-log.jsonl').write_text(json.dumps(linha) + '\n')
    st = R.montar_status(tmp_path)
    assert st['warming_up'] == {'frxEURUSD': '4/50'}
    linha.pop('warming_up')
    (tmp_path / 'cycle-log.jsonl').write_text(json.dumps(linha) + '\n')
    assert 'warming_up' not in R.montar_status(tmp_path)
