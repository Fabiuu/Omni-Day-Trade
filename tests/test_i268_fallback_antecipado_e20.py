"""Issue #268 (decisão registrada 09/12): FALLBACK_FORCADO em duas frentes.
Frente (a): reserva antecipada no E-20 (cancelamento do pipeline com o
candidato pronto; teto E-12/E-8 segue como rede; precedencia sobre o teto).
Frente (b): o ramo do painel no_quorum alimenta o candidato com o lado
forcado computado dos votos validos do candle. Regra de regressao:
1 entrada por slot de 15 min mesmo com quorum lento."""
import inspect
import subprocess
from pathlib import Path

import scripts.aceite_1_live_demo as runner
import scripts.launcher_demo_continuo as L
from tests.test_launcher_demo_continuo import _cfg

_ENV_ON = {'ODT_FALLBACK_ANTECIPADO_E20': '1'}
_CTRL = (Path(__file__).resolve().parent.parent
         / 'ops/host/controlador-ensaio1-live-demo.ps1')


def _veredito(agora, borda, **kw):
    args = dict(comprando=False, despacho_pronto=False, traded=False,
                tem_candidato=True, habilitado=True, env=_ENV_ON)
    args.update(kw)
    return runner._fallback_antecipado_veredito(agora, borda, **args)


def test_constante_e20():
    assert runner.TETO_FALLBACK_ANTECIPADO_S == 20


def test_desligado_sem_tolerancia_demo():
    assert _veredito(899980, 900000, habilitado=False) == 'desligado'


def test_desligado_sem_env():
    assert _veredito(899980, 900000, env={}) == 'desligado'


def test_espera_fora_da_janela():
    assert _veredito(899975, 900000) == 'espera'  # E-25
    assert _veredito(899979, 900000) == 'espera'  # E-21


def test_nao_sem_candidato_mesmo_dentro_da_janela():
    # sem candidato a rede legada (teto E-12/E-8) segue byte-identica
    assert _veredito(899980, 900000, tem_candidato=False) == 'nao'
    assert _veredito(900000, 900000, tem_candidato=False) == 'nao'


def test_nao_com_compra_em_voo_despacho_pronto_ou_traded():
    assert _veredito(899980, 900000, comprando=True) == 'nao'
    assert _veredito(899980, 900000, despacho_pronto=True) == 'nao'
    assert _veredito(899980, 900000, traded=True) == 'nao'


def test_cancela_no_e20_e_depois():
    assert _veredito(899980, 900000) == 'cancela'  # E-20
    assert _veredito(899990, 900000) == 'cancela'  # E-10
    assert _veredito(900000, 900000) == 'cancela'  # borda


def test_quorum_lento_dispara_uma_vez_no_e20():
    # Clock walk E-25 -> borda: o timer age no PRIMEIRO 'cancela' e sai
    # do loop (cancelou=True + return) — 1 disparo por slot, no E-20.
    disparos = []
    for delta in range(25, -1, -1):
        if _veredito(900000 - delta, 900000) == 'cancela':
            disparos.append(delta)
            break
    assert disparos == [20]


def test_coleta_acima_de_20s_dispara_no_primeiro_da_janela():
    # Coleta lenta (passos de 7s, ciclo > 20s): o cancelamento sai no
    # PRIMEIRO instante em/alem do E-20, sem depender do timer_e8.
    disparos = []
    for delta in range(28, -1, -7):
        if _veredito(900000 - delta, 900000) == 'cancela':
            disparos.append(delta)
            break
    assert disparos == [14]  # E-28, E-21 (espera), E-14 (1o na janela)


def test_quorum_lento_sem_candidato_nunca_dispara():
    vereditos = {_veredito(900000 - d, 900000, tem_candidato=False)
                 for d in range(25, -1, -1)}
    assert vereditos == {'nao'}


def test_label_timer_e20_quando_antecipado():
    assert runner._fallback_gatilho_log(True, antecipado=True) == 'timer_e20'


def test_label_legado_byte_identico_sem_kwarg():
    assert runner._fallback_gatilho_log(True) == 'timer_e8'
    assert runner._fallback_gatilho_log(False) == 'fila_esgotada'
    assert runner._fallback_gatilho_log(
        True, antecipado=False) == 'timer_e8'
    assert runner._fallback_gatilho_log(
        False, antecipado=True) == 'fila_esgotada'


def test_registra_candidato_forcado_shape():
    aprovados = {}
    runner._registra_candidato_forcado(
        aprovados, 'frxAUDCAD', direction='CALL',
        collected={'records': {}}, selection=None,
        quorum_forcado='CALL', desempate='maioria:3x1',
        anchor_mono=1.5, anchor_utc=900000)
    m = aprovados['frxAUDCAD']
    assert set(m) == {'direction', 'collected', 'selection',
                      'quorum_forcado', 'desempate', 'anchor_mono',
                      'anchor_utc'}
    assert m['direction'] == 'CALL'
    assert m['quorum_forcado'] == 'CALL'
    assert m['desempate'] == 'maioria:3x1'
    assert m['anchor_utc'] == 900000


def test_wiring_no_timer_e_na_borda():
    src = inspect.getsource(runner.run)
    assert "_fb_antecipado = {'disparou': False}" in src
    assert '_fallback_antecipado_veredito(' in src
    assert "_fb_antecipado['disparou'] = True" in src
    assert "_e8['cancelou'] = True" in src
    assert 'antecipado=_fb_antecipado' in src
    # frente (b): ramo do painel no_quorum registra o candidato via
    # helper (o caminho normal mantem o dict inline, pinado pelo
    # teste v22x37i); lado forcado computado nos 2 caminhos.
    assert src.count('_registra_candidato_forcado(') == 1
    assert src.count('_lado_forcado_demo96(') >= 2
    # ramo no_quorum do painel: lado forcado computado dos votos validos
    # do candle e registrado ANTES do continue (sem isto o ensaio ficava
    # sem candidato - trial_20261209-080400).
    assert 'quorum_forcado=_lado_fb,' in src
    assert 'desempate=_desempate_fb,' in src
    i_reg = src.index('quorum_forcado=_lado_fb,')
    i_cont = src.index('_entries_puladas.add(entry_s)', i_reg)
    assert i_reg < i_cont


def test_launcher_do_soak_liga_a_env_e20(tmp_path):
    vistos = {}

    def run_falso(argv, **kw):
        vistos.update(kw.get('env') or {})
        kw['stdout'].write(b'ok\n')
        kw['stdout'].flush()
        return subprocess.CompletedProcess(args=argv, returncode=0)

    L._spawn_default(_cfg(tmp_path), 900005, run=run_falso)
    assert vistos['ODT_FALLBACK_ANTECIPADO_E20'] == '1'
    assert vistos['ODT_TETO_FALLBACK_E12'] == '1'  # rede legada preservada


def test_controlador_do_ensaio_exporta_e20_e_quorum_5de8():
    txt = _CTRL.read_text(encoding='utf-8')
    assert "$env:ODT_FALLBACK_ANTECIPADO_E20='1'" in txt
    assert "$env:ODT_QUORUM_5DE8='1'" in txt
