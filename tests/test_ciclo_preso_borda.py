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


def test_skip_janela_fechada_relogio_fake_mais_de_75s_zero_ciclo_preso(
        tmp_path):
    # Borda pulada com janela fechada: log do skip + borda resolvida,
    # depois silencio de proposito ate a proxima janela.
    j = {'on': True}
    v, r, ev = _v(tmp_path, j)
    v.verifica()                # janela abriu
    r.t += 10
    v.beat_ciclo()              # linha janela_deriv_fechada no log
    v.borda_resolvida()         # skip pre-pipeline resolve a borda
    for _ in range(8):          # 200 s de silencio dentro da janela
        r.t += 25
        assert v.verifica() == []
    assert ev == [] and v.eventos == []
    # Janela fecha e reabre: deteccao de preso real segue valendo.
    j['on'] = False
    r.t += 600
    assert v.verifica() == []
    j['on'] = True
    assert v.verifica() == []   # janela acabou de abrir
    r.t += 76                   # sem marco e sem resolver: preso real
    assert [e[0] for e in v.verifica()] == ['CICLO_PRESO']
    assert ev == ['CICLO_PRESO']


def test_beat_progresso_empurra_mas_nao_mascara_travamento(tmp_path):
    j = {'on': True}
    v, r, ev = _v(tmp_path, j)
    v.verifica()
    r.t += 70
    v.beat_progresso()          # marco real: par pre-coletado/votado
    r.t += 70                   # 140 s desde a abertura, 70 do marco
    assert v.verifica() == [] and ev == []
    r.t += 10                   # 80 s sem novo marco: travamento real
    assert [e[0] for e in v.verifica()] == ['CICLO_PRESO']


def test_runner_resolve_borda_nos_quatro_skips_pre_pipeline():
    src = (Path(__file__).resolve().parent.parent / 'scripts'
           / 'aceite_1_live_demo.py').read_text(encoding='utf-8')
    # Ancora no primeiro skip pre-pipeline: os mesmos motivos tambem
    # aparecem dentro do pipeline, onde quem resolve e o fim dele.
    base = src.index("gate_reason='sem_reserva_valida_demo96'")
    for motivo in ('sem_reserva_valida_demo96', 'par_fora_universo',
                   'janela_deriv_fechada',
                   'contrato_indisponivel_janela'):
        i = src.index("gate_reason='%s'" % motivo, base)
        trecho = src[i:src.index('continue', i)]
        assert '_vigia.borda_resolvida()' in trecho, motivo
    # Quatro skips pre-pipeline + fim do pipeline, nada alem disso.
    assert src.count('_vigia.borda_resolvida()') == 5


def test_runner_bate_progresso_em_marcos_reais_coleta_e_votacao():
    src = (Path(__file__).resolve().parent.parent / 'scripts'
           / 'aceite_1_live_demo.py').read_text(encoding='utf-8')
    i = src.index('async def _coleta_com_teto_u25')
    j = src.index('_role_inputs_borda = await coletar_top_n')
    assert '_vigia.beat_progresso()' in src[i:j]
    # Bug 25: beat apos a onda unica + espera do atlas paralelo.
    assert '_vigia.beat_progresso()' in src[j:j + 1400]
    k = src.index('async def _prep_voto_com_progresso')
    m = src.index('async def _prep_voto_par')
    assert '_vigia.beat_progresso()' in src[k:m]
    n = src.index('_res_lote = await votar_top_n')
    assert '_prep_voto_com_progresso' in src[n:n + 400]
