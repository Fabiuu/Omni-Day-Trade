"""v22x37i: reproducao da causa-raiz do dry ee545414 (AUDCAD 00:14:58Z).

O FALLBACK_FORCADO reusa os votos da borda (received_mono de ~60 s antes)
mas o laco do ciclo reexecuta `anchor_mono = monotonic()` (runner ~9235)
e o binder recebe essa ancora NOVA. vote_is_fresh: recebimento ANTERIOR
a ancora E idade > 30 s = stale; a re-selecao nao da CALL/PUT e levanta
persisted_direction_selection_mismatch. Teste so de diagnostico: NAO
afrouxa o binder; prova a causa e que a ancora original passa.
"""
import pytest

from engine.application.forex_decision_evidence import (
    bind_decision_evidence, EvidenceBindingError)
from test_forex_decision_evidence import fixture


def _args(now_mono, anchor):
    a = fixture()
    a['received_mono'] = {k: 100 for k in a['received_mono']}
    a['now_mono'] = now_mono
    a['cycle_anchor_mono'] = anchor
    return a


def test_ancora_original_com_votos_60s_antigos_passa():
    a = _args(now_mono=160, anchor=90)  # recebimento >= ancora: fresco
    assert bind_decision_evidence(**a).direction == 'CALL'
    a['conn'].close()


def test_ancora_reiniciada_no_fallback_torna_os_votos_stale():
    a = _args(now_mono=160, anchor=155)  # ancora nova (fallback E-8)
    with pytest.raises(EvidenceBindingError) as ei:
        bind_decision_evidence(**a)
    assert 'persisted_direction_selection_mismatch' in str(ei.value)
    a['conn'].close()


def test_ancora_reiniciada_mas_votos_recentes_passa():
    a = _args(now_mono=120, anchor=118)  # idade 20 s <= 30: ainda ok
    assert bind_decision_evidence(**a).direction == 'CALL'
    a['conn'].close()


def test_voto_de_outro_candle_segue_recusado_com_ancora_guardada():
    # recebimento ANTERIOR a ancora do ciclo e idade > 30 s = candle/
    # ciclo anterior: o binder continua recusando (nada afrouxado).
    a = _args(now_mono=160, anchor=130)
    a['received_mono'] = {k: 100 for k in a['received_mono']}
    with pytest.raises(EvidenceBindingError) as ei:
        bind_decision_evidence(**a)
    assert 'persisted_direction_selection_mismatch' in str(ei.value)
    a['conn'].close()


def test_votos_60s_mesmo_ciclo_passam_com_ancora_da_coleta():
    # caso real do AUDCAD: ancora da coleta (t=90), votos recebidos em
    # t=100 (mesmo cycle_id), reserva 60 s depois (t=160).
    a = _args(now_mono=160, anchor=90)
    b = bind_decision_evidence(**a)
    assert b.direction == 'CALL'
    a['conn'].close()


def test_runner_fallback_reusa_ancora_guardada_na_coleta():
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / 'scripts'
           / 'aceite_1_live_demo.py').read_text(encoding='utf-8')
    assert "anchor_mono=anchor_mono,\n                            anchor_utc=anchor_utc)" in src
    assert "_ap_anc = ((_aprovados_borda.get(symbol) or {})\n                               if _fallback_este else {})" in src
    assert "anchor_mono = _ap_anc['anchor_mono']" in src
    # fora do fallback a ancora segue nova a cada coleta
    assert "anchor_mono = monotonic()\n                        anchor_utc = utc()" in src
