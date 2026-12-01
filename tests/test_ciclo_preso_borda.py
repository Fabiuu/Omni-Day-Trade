"""pacote7: borda resolvida nao conta como ciclo preso (falso positivo do
dry 4ad72920 em 04:15:30 e 04:30:41)."""
from pathlib import Path

from engine.ops import ciclo_preso as cp


class Rel:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _v(tmp_path, janela):
    r = Rel()
    ev = []
    v = cp.VigiaCicloPreso(
        tmp_path, em_janela=lambda: janela['on'], mono=r, limite_loop=10 ** 6,
        emite=lambda raiz, mod, cod, cls, msg: ev.append(cod))
    return v, r, ev


def test_borda_resolvida_cedo_nao_dispara():
    import tempfile
    d = Path(tempfile.mkdtemp())
    j = {'on': True}
    v, r, ev = _v(d, j)
    v.verifica()
    r.t += 40
    v.beat_ciclo()          # ultima linha de log da borda
    v.borda_resolvida()     # pipeline terminou
    r.t += 90               # silencio de 90 s ainda dentro da janela
    assert v.verifica() == [] and ev == []


def test_sem_resolver_a_coleta_muda_ainda_dispara():
    import tempfile
    d = Path(tempfile.mkdtemp())
    j = {'on': True}
    v, r, ev = _v(d, j)
    v.verifica()
    r.t += 40
    v.beat_ciclo()
    r.t += 90
    assert [e[0] for e in v.verifica()] == ['CICLO_PRESO']


def test_proxima_janela_rearma():
    import tempfile
    d = Path(tempfile.mkdtemp())
    j = {'on': True}
    v, r, ev = _v(d, j)
    v.verifica()
    v.borda_resolvida()
    r.t += 100
    assert v.verifica() == []
    j['on'] = False
    r.t += 600
    v.verifica()            # fora da janela: limpa o resolvida
    j['on'] = True
    v.verifica()
    r.t += 90               # nova janela, pipeline nunca resolveu
    assert [e[0] for e in v.verifica()] == ['CICLO_PRESO']


def test_loop_preso_nao_e_silenciado_pela_borda_resolvida():
    import tempfile
    d = Path(tempfile.mkdtemp())
    r = Rel()
    ev = []
    v = cp.VigiaCicloPreso(
        d, em_janela=lambda: True, mono=r, limite_loop=60,
        emite=lambda raiz, mod, cod, cls, msg: ev.append(cod))
    v.borda_resolvida()
    r.t += 61
    assert [e[0] for e in v.verifica()] == ['LOOP_PRESO']


def test_runner_chama_borda_resolvida_depois_do_pipeline():
    src = (Path(__file__).resolve().parent.parent / 'scripts'
           / 'aceite_1_live_demo.py').read_text(encoding='utf-8')
    i = src.index('_rc_pipe = await _pipeline_pares()')
    assert '_vigia.borda_resolvida()' in src[i:i + 2500]
