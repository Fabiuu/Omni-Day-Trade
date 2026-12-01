"""v22x37zz: aviso de queda no launcher continuo e na bandeja (so aviso)."""
import json
import threading
import time
from pathlib import Path

from engine import reporting_desempenho as rd
from engine.launcher import __main__ as lm
from scripts import launcher_demo_continuo as ldc

DIA = 86400


def _ops_abaixo(root, agora):
    """3 dias seguidos com janela de 50 ops abaixo do break-even."""
    d = Path(root) / 'ops' / 'DEMO'
    d.mkdir(parents=True)
    n = 0
    for dia in range(3, -1, -1):
        for k in range(60):
            n += 1
            res = 'win' if k % 5 == 0 else 'loss'  # 20% de acerto
            op = {'schema_version': 1, 'operation_id': 'op:%d' % n,
                  'conta': 'DEMO', 'symbol': 'frxEURUSD',
                  'direction': 'CALL',
                  'decided_at': agora - dia * DIA - (60 - k) * 60,
                  'result': res, 'profit': 0.85 if res == 'win' else -1.0,
                  'confidence': 0.6, 'provenance': 'demo_verified',
                  'code_hash': 'a' * 40}
            (d / ('op_%d.json' % n)).write_text(json.dumps(op))


def test_grava_e_le_alerta_atomico_e_sem_dado(tmp_path):
    assert rd.le_alerta(tmp_path) is None  # ausente = sem aviso
    agora = 1_800_000_000
    _ops_abaixo(tmp_path, agora)
    doc = rd.grava_alerta(tmp_path, agora=agora)
    assert doc['alerta'] is True
    assert rd.le_alerta(tmp_path, agora=agora + 10) is True
    assert rd.le_alerta(tmp_path, agora=agora + 4 * 3600) is None  # velho
    assert not list(tmp_path.glob('*.tmp'))


def test_grava_alerta_dir_vazio_nunca_levanta(tmp_path):
    doc = rd.grava_alerta(tmp_path / 'nao_existe')
    assert doc is None


def test_tick_do_continuo_throttle_e_evento_so_na_mudanca(tmp_path):
    class Cfg:
        work_root = str(tmp_path)
    agora = 1_800_000_000
    _ops_abaixo(tmp_path, agora)
    est = {'ultimo': None, 'mono': None}
    ldc._alerta_queda_tick(Cfg, est, agora=lambda: agora)
    ldc._alerta_queda_tick(Cfg, est, agora=lambda: agora + 100)  # throttle
    ldc._alerta_queda_tick(Cfg, est, agora=lambda: agora + 1000)  # igual
    linhas = (tmp_path / 'launcher-continuo.jsonl').read_text().splitlines()
    assert len(linhas) == 1 and json.loads(linhas[0])['alerta'] is True


def test_tick_falha_nao_levanta(tmp_path):
    class Cfg:
        work_root = str(tmp_path / 'nao' / 'existe')
    ldc._alerta_queda_tick(Cfg, {'ultimo': None, 'mono': None})


def test_bandeja_mostra_alerta_e_restaura_status(tmp_path):
    agora = int(time.time())
    _ops_abaixo(tmp_path, agora)
    rd.grava_alerta(tmp_path, agora=agora)

    class Tray:
        def __init__(self):
            self.chamadas = []

        def set_status(self, *a):
            self.chamadas.append(a)
            return True
    tray = Tray()
    parar = threading.Event()
    lm._alerta_queda_poll(str(tmp_path), {'tray': tray},
                          [('running', '')], parar, intervalo_s=0.05)
    for _ in range(60):
        if tray.chamadas:
            break
        time.sleep(0.05)
    assert tray.chamadas[0] == (lm.ALERTA_TEXTO,)
    (tmp_path / 'alerta-queda.json').write_text(json.dumps(
        {'alerta': False, 'motivo': 'ok', 'dias': 3, 'ts': int(time.time())}))
    for _ in range(60):
        if len(tray.chamadas) > 1:
            break
        time.sleep(0.05)
    assert tray.chamadas[1] == ('running', '')
    parar.set()


def test_sem_dados_grava_alerta_false_e_nao_none(tmp_path):
    (tmp_path / 'ops' / 'DEMO').mkdir(parents=True)
    doc = rd.grava_alerta(tmp_path, agora=1_800_000_000)
    assert doc is not None and doc['alerta'] is False
    assert doc['dias'] == 3 and doc['motivo'] == 'dados_insuficientes'
