"""update1 (rotulo do fallback, decisão registrada): a linha APROVADA do
FALLBACK_FORCADO leva fallback_gatilho e a marca de quorum forcado
separada; o Diario (_valida_decisao) mostra o GATILHO (timer E-8s /
fila esgotada) como motivo e so sufixa 'quorum forcado (DEMO)' quando
o quorum foi forcado de verdade. gate_reason NAO muda (contrato dos
testes v22x37a/b/c/i).
"""
import scripts.aceite_1_live_demo as runner
from engine.application import forex_demo_relay as relay


def _linha(**kw):
    base = {'ts_epoch': 1764513000, 'symbol': 'frxEURUSD',
            'approved': True, 'direction': 'CALL',
            'gate_reason': 'FALLBACK_FORCADO',
            'fallback_origem': 'voto_borda'}
    base.update(kw)
    return base


def test_gatilho_log_timer_e_fila():
    assert runner._fallback_gatilho_log(True) == 'timer_e8'
    assert runner._fallback_gatilho_log(False) == 'fila_esgotada'
    assert runner._fallback_gatilho_log(None) == 'fila_esgotada'


def test_motivo_mostra_timer_e8_sem_sufixo_com_quorum_normal():
    dec = relay._valida_decisao(_linha(fallback_gatilho='timer_e8'))
    assert dec['acao'] == 'CALL'
    assert dec['motivo'] == 'timer E-8s (DEMO)'


def test_motivo_mostra_fila_e_sufixo_quando_forcado():
    dec = relay._valida_decisao(_linha(
        fallback_gatilho='fila_esgotada', quorum_forcado='sim'))
    assert dec['motivo'] == 'fila esgotada (DEMO) ; quorum forcado (DEMO)'


def test_sem_gatilho_texto_legado():
    dec = relay._valida_decisao(_linha())
    assert dec['motivo'] == 'FALLBACK_FORCADO'


def test_gate_reason_nao_mudou():
    dec = relay._valida_decisao(_linha(fallback_gatilho='timer_e8'))
    # a linha segue approved com acao CALL; o contrato do gate_reason
    # fica no ciclo (pinned por test_v22x37a/b/c/i), nao no rotulo.
    assert dec['acao'] == 'CALL' and dec['symbol'] == 'frxEURUSD'


def test_linha_aprovada_no_codigo_leva_gatilho_e_quorum():
    import re
    src = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    bloco = re.search(
        r"approved=True,\s*\n\s*gate_reason='FALLBACK_FORCADO',.*?"
        r"decisao_antes_borda_s=", src, re.S)
    assert bloco, 'bloco da linha aprovada FALLBACK nao achado'
    assert 'fallback_gatilho=_fallback_gatilho_log(' in bloco.group(0)
    assert "'quorum_forcado': 'sim'" in bloco.group(0)


def test_pre_linhas_usam_o_mesmo_helper():
    src = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    assert src.count('fallback_gatilho=(\n'
                     '                                              '
                     '_fallback_gatilho_log(') == 2
    assert "fallback_gatilho=(\n                                              'timer_e8'" not in src
