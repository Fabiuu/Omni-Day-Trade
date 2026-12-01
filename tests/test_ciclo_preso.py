import json
import time
from pathlib import Path

from engine.ops import ciclo_preso as cp


class Relogio:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _vigia(tmp_path, janela, **kw):
    r = Relogio()
    eventos = []
    v = cp.VigiaCicloPreso(
        tmp_path, em_janela=lambda: janela['on'], mono=r,
        emite=lambda raiz, mod, cod, cls, msg: eventos.append((cod, msg)),
        **kw)
    return v, r, eventos


def test_flag_default_off_e_limite_valido():
    assert cp.ativo({}) is False
    assert cp.ativo({'ODT_CICLO_PRESO': '1'}) is True
    assert cp.limite_ciclo_s({}) == cp.LIMITE_PADRAO_S
    assert cp.limite_ciclo_s({'ODT_CICLO_PRESO_LIMITE_S': 'x'}) == cp.LIMITE_PADRAO_S
    assert cp.limite_ciclo_s({'ODT_CICLO_PRESO_LIMITE_S': '1'}) == cp.LIMITE_PADRAO_S
    assert cp.limite_ciclo_s({'ODT_CICLO_PRESO_LIMITE_S': '90'}) == 90.0


def test_loop_preso_um_evento_por_episodio_e_rearma(tmp_path):
    v, r, ev = _vigia(tmp_path, {'on': False}, limite_loop=60)
    r.t += 61
    assert [e[0] for e in v.verifica()] == ['LOOP_PRESO']
    r.t += 30
    assert v.verifica() == []
    v.beat_loop()
    r.t += 61
    assert [e[0] for e in v.verifica()] == ['LOOP_PRESO']
    assert [e[0] for e in ev] == ['LOOP_PRESO', 'LOOP_PRESO']
    assert (tmp_path / 'ciclo-preso-pilhas.log').exists()


def test_ciclo_silencioso_fora_da_janela_nao_e_preso(tmp_path):
    j = {'on': False}
    v, r, ev = _vigia(tmp_path, j, limite_ciclo=75, limite_loop=10 ** 9)
    r.t += 800
    assert v.verifica() == []
    assert ev == []


def test_ciclo_na_janela_conta_so_desde_a_abertura(tmp_path):
    j = {'on': False}
    v, r, ev = _vigia(tmp_path, j, limite_ciclo=75, limite_loop=10 ** 9)
    r.t += 800
    j['on'] = True
    assert v.verifica() == []          # janela acabou de abrir
    r.t += 70
    assert v.verifica() == []          # ainda dentro do limite
    r.t += 10
    assert [e[0] for e in v.verifica()] == ['CICLO_PRESO']
    r.t += 100
    assert v.verifica() == []          # um por episodio
    v.beat_ciclo()
    r.t += 80
    assert [e[0] for e in v.verifica()] == ['CICLO_PRESO']


def test_batimento_do_ciclo_evita_evento(tmp_path):
    j = {'on': True}
    v, r, ev = _vigia(tmp_path, j, limite_ciclo=75, limite_loop=10 ** 9)
    for _ in range(10):
        r.t += 60
        v.beat_ciclo()
        assert v.verifica() == []


def test_thread_real_registra_no_canal_de_erros(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_ERROS_LOG', '1')
    v = cp.VigiaCicloPreso(tmp_path, em_janela=lambda: True,
                           limite_ciclo=0.2, limite_loop=10 ** 9,
                           intervalo_s=0.05)
    v.iniciar()
    t0 = time.time()
    while not v.eventos and time.time() - t0 < 5:
        time.sleep(0.05)
    v.parar()
    assert v.eventos and v.eventos[0][0] == 'CICLO_PRESO'
    linhas = (tmp_path / 'invalid-responses.jsonl').read_text(
        encoding='utf-8').splitlines()
    d = json.loads(linhas[0])
    assert d['role'] == 'CICLO_PRESO' and d['model'] == 'vigia'
    assert 'SOLUCAO' in d['body'] and 'ciclo-preso-pilhas.log' in d['body']
    assert (tmp_path / 'ciclo-preso-pilhas.log').stat().st_size > 0


def test_runner_so_cria_vigia_com_a_flag_e_bate_no_log_cycle():
    raiz = Path(__file__).resolve().parents[1]
    src = (raiz / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert 'if _ciclo_preso.ativo():' in src
    assert ('        cycle_log.flush()\n        if _vigia is not None:\n'
            '            _vigia.beat_ciclo()\n') in src


def test_perfil_do_launcher_liga_o_vigia():
    from scripts import launcher_demo_continuo as lc
    assert lc._PERFIL_ENV_FIXA['ODT_CICLO_PRESO'] == '1'
