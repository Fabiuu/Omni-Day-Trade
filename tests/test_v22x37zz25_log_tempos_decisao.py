"""v22x37zz25 (decisão registrada): log aditivo na borda do fallback: quote_s,
reserva_s, hora da decisao separada da aprovacao e as saidas que eram
silenciosas apos o no_quorum. Prova ESTRUTURAL (fonte do run); o efeito
com votos reais so o dry no Windows prova."""
import inspect
import re

import scripts.aceite_1_live_demo as runner

SRC = inspect.getsource(runner.run)


def test_allowlist_do_log_tem_os_campos_novos():
    # log_cycle e interna ao run: a allowlist esta no fonte do run.
    for campo in ("'quote_s'", "'reserva_s'", "'decisao_ts'",
                  "'decisao_antes_borda_s'"):
        assert campo in SRC, campo


def test_decisao_ts_tomado_junto_do_fim_da_decisao():
    assert re.search(r"decisao_fim = monotonic\(\)\s+_decisao_ts = utc_borda\(\)",
                     SRC)


def test_linha_aprovada_do_fallback_leva_os_tempos():
    i = SRC.index("gate_reason='FALLBACK_FORCADO',\n"
                  "                                  fallback_origem=_fb_origem,")
    # Rotulo do fallback (update1, decisão registrada): gatilho + marca de
    # quorum forcado aditivos entre fallback_origem e cycle_id; os
    # tempos seguem obrigatorios na mesma linha.
    trecho = SRC[i:i + 1400]
    for campo in ('fallback_gatilho=_fallback_gatilho_log(',
                  "'quorum_forcado': 'sim'", 'cycle_id=cycle_id',
                  'quote_s=_quote_s', "reserva_s=_fases_tail.get('reserva_s')",
                  'decisao_ts=', 'decisao_antes_borda_s='):
        assert campo in trecho, campo


def test_quote_medido_em_torno_da_proposal():
    assert re.search(r"_quote_t0 = monotonic\(\)\s+try:\s+quote = await "
                     r"asyncio.wait_for\(\s+session.proposal", SRC)
    assert '_quote_s = round(monotonic() - _quote_t0, 3)' in SRC


def test_saidas_silenciosas_agora_logam():
    assert "gate_reason='quote_invalid'" in SRC
    assert "gate_reason='forcado_sem_lado'" in SRC
    i = SRC.index("reason='quote_invalid'")
    assert 'log_cycle(' in SRC[i:i + 400]
