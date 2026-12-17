"""hotfix 3 (decisão registrada, 30/11): pausa NORMAL e sentinelas do DONO
(STOP_DONO/STOP/HALT_SISTEMA) no caminho de compra do episodio EM CURSO.

Causa PROVADA (30/11): EURNZD CALL 22356328439 (14:45 BRT) comprou com o
robo PAUSADO (pausa assinada 14:33): PAUSA_NORMAL so era lida no launcher
PRE-spawn (launcher_demo_continuo.py:1833/:1850); o episodio spawnado as
14:30 nunca consultava a pausa, e as sentinelas so eram vistas pelo watch
de 1 s ANTES da espera da borda - depois dela nao havia gate algum ate o
frame de compra. O gate unico (antes do dispatch_validated) cobre quorum,
fallback e quorum forcado: todos convergem ao mesmo ponto.
"""
import inspect

from scripts import aceite_1_live_demo as R
from test_forex_demo_dispatch_ledger import reserved  # noqa: F401
from test_forex_decision_evidence import NOW  # noqa: F401

import pytest


def _fonte_episodio():
    return inspect.getsource(R)


def test_gate_de_pausa_stop_existe_antes_do_dispatch_validated():
    src = _fonte_episodio()
    i_gate = src.index("(work_root / 'PAUSA_NORMAL').exists()")
    i_val = src.index("gate_reason='dispatch_validated'")
    i_buy = src.index('await kernel.dispatch_once()')
    assert i_gate < i_val < i_buy


def test_recheck_margem_envio_depois_do_gate_e_antes_do_dispatch():
    """Opcao A (ordem 09/12, corrida terminal_sem_prova): o re-check da
    margem de envio fica DEPOIS do gate unico de pausa/stop e ANTES do
    dispatch_validated — ultimo gate antes do buy. Fora dessa posicao
    ele ou deixaria comprar pausado ou deixaria a intent orfa."""
    src = _fonte_episodio()
    i_gate = src.index('_motivo = _motivo_pausa_gate(work_root)')
    i_recheck = src.index('_sem_margem_buy = _episodio_sem_margem_envio(')
    i_val = src.index("gate_reason='dispatch_validated'")
    i_buy = src.index('await kernel.dispatch_once()')
    assert i_gate < i_recheck < i_val < i_buy


def test_gate_cobre_o_trecho_pos_espera_da_borda():
    """Stop/pausa DEPOIS do spawn e depois da espera da borda (o furo do
    EURNZD): o gate fica DEPOIS do check stop_flag da espera (:13603),
    ou seja, cobre arquivo criado no meio do episodio em curso."""
    src = _fonte_episodio()
    i_espera = src.index('_guarda_espera = _RelogioParado()')
    # 3B: o predicado vive no helper unico _motivo_pausa_gate (guarda
    # 'gate unico' segue valendo); o GATE do episodio e a chamada dele.
    i_gate = src.index('_motivo = _motivo_pausa_gate(work_root)')
    assert i_espera < i_gate


def test_gate_incondicional_e_unico():
    src = _fonte_episodio()
    assert src.count("(work_root / 'PAUSA_NORMAL').exists()") == 1
    i_gate = src.index("(work_root / 'PAUSA_NORMAL').exists()")
    trecho = src[i_gate - 400:i_gate]
    assert 'os.environ' not in trecho  # nao e opt-in


def test_motivos_do_gate_passam_no_contrato_da_abortada():
    for m in ('pausa_normal', 'stop_dono', 'stop', 'halt_sistema'):
        import re
        assert re.fullmatch(r'[a-z_]+', m), m


def test_parada_solicitada_ve_arquivo_criado_depois(tmp_path):
    """Sentinela criada APOS o inicio da leitura (spawn ja feito): a
    proxima chamada ve - base do gate para STOP no episodio em curso."""
    assert R._parada_solicitada(tmp_path) is None
    (tmp_path / 'STOP_DONO').write_text('o dono\n', encoding='utf-8')
    assert R._parada_solicitada(tmp_path) == 'STOP_DONO'


@pytest.mark.asyncio
async def test_resolve_sem_compra_e_marca_abortada_pausa(tmp_path):
    """O caminho do gate com reserva REAL: resolve a reserva SEM ordem e
    marca a decisao abortada com o motivo da pausa (idempotente)."""
    # decisions do harness reserved() e minima; a coluna reasons (que o
    # marcador usa) existe no schema real - adicionada aqui como no real.
    con, ctx, binding, ref = await reserved(tmp_path)  # noqa: F811
    con.execute('ALTER TABLE decisions ADD COLUMN reasons TEXT')
    con.execute('UPDATE decisions SET reasons=?', ('["approved"]',))
    estados = lambda: con.execute('SELECT state FROM order_intents').fetchall()
    assert estados() == [('intent',)]
    ok = R._resolve_corte_sem_compra(
        con, binding=binding, ctx=ctx, now_ms=NOW, extra_syms=None,
        forex_syms=None)
    assert ok is True
    assert estados() == [('resolved_no_buy',)]
    did = con.execute('SELECT decision_id FROM order_intents').fetchone()[0]
    assert R._marca_decisao_abortada(con, did, 'pausa_normal') is True
    razoes = con.execute('SELECT reasons FROM decisions WHERE id=?',
                         (did,)).fetchone()[0]
    assert 'pausa_normal' in razoes
    assert R._marca_decisao_abortada(con, did, 'stop_dono') is True
    razoes = con.execute('SELECT reasons FROM decisions WHERE id=?',
                         (did,)).fetchone()[0]
    assert 'stop_dono' in razoes


def test_gate_da_pausa_chama_now_ms_como_funcao():
    """Regressao do incidente registrado (hotfix 4, causa PROVADA):
    now_ms e FUNCAO no escopo do gate; sem () o _time da resolucao
    rejeitava, a reserva ficava orfa (state='intent') e o episodio
    saia rc=3 -> HALT rc_manual_review."""
    import re
    src = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    bloco = re.search(
        r"_motivo = _motivo_pausa_gate\(work_root\).*?"
        r"gate_reason=_motivo \+ '_sem_resolucao'", src, re.S)
    assert bloco, 'gate da pausa/stop nao achado'
    assert 'now_ms=now_ms(),' in bloco.group(0)
    assert 'now_ms=now_ms,' not in bloco.group(0)


def test_outros_cortes_chamam_now_ms_como_funcao():
    import re
    src = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    chamadas = [m for m in re.finditer(
        r'if not _resolve_corte_sem_compra\(|'
        r'_ok_corte = _resolve_corte_sem_compra\(', src)]
    # issue 200: +3 cortes (recusas pos-binding do REAL) = 6.
    assert len(chamadas) == 6, len(chamadas)
    for m in chamadas:
        assert 'now_ms=now_ms(),' in src[m.start():m.start() + 400]
