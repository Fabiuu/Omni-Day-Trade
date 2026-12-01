"""ODT_MOTIVO_VOTO (opt-in): campo 'motivo' de vocabulario fechado por voto."""
import pathlib

import scripts.aceite_1_live_demo as m


def test_voto_ok_com_e_sem_rota():
    assert m.motivo_voto(dict(status='available', rota_real='groq:gpt')) \
        == 'voto_ok:groq:gpt'
    assert m.motivo_voto(dict(status='available')) == 'voto_ok'


def test_abstencoes_e_invalidos():
    assert m.motivo_voto(dict(status='unavailable',
                              reason_code='timeout')) == 'timeout'
    assert m.motivo_voto(dict(status='unavailable',
                              reason_code='invalid_response',
                              invalid_motivo='json_truncado',
                              falha_clara='favor_finish_length')) \
        == 'invalid_response:json_truncado:favor_finish_length'
    assert m.motivo_voto(dict(status='unavailable')) == 'sem_codigo'


def test_texto_livre_nunca_entra():
    r = m.motivo_voto(dict(status='unavailable', reason_code='a b; DROP',
                           invalid_motivo='x' * 100))
    assert r == 'sem_codigo'


def test_so_com_flag_opt_in():
    src = pathlib.Path(m.__file__).read_text(encoding='utf-8')
    assert "ODT_MOTIVO_VOTO') == '1'" in src
