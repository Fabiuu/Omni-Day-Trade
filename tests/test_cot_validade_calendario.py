"""COT: validade por published_at com feriado; regra 2x anunciada sem datas inventadas."""
import datetime as dt
from zoneinfo import ZoneInfo

import engine.data.cot_semanal as C

NY = ZoneInfo('America/New_York')


def _t(y, m, d, h=15, mi=30):
    return dt.datetime(y, m, d, h, mi, tzinfo=NY).timestamp()


PUB = _t(2026, 11, 20)


def test_validade_cobre_o_thanksgiving_ate_a_segunda_e_um_dia():
    ate = C.validade_ate(PUB)
    assert ate >= _t(2026, 11, 30) + 86400.0 - 1
    assert ate > PUB + C.VALIDADE_S               # mais que 8 dias
    assert ate <= PUB + C.VALIDADE_MAX_S


def test_sem_feriado_continua_8_dias():
    pub = _t(2026, 12, 4)                           # proxima 11/12: +7 d, +1 d = 8 d
    assert C.validade_ate(pub) == pub + C.VALIDADE_S


def test_teto_14_dias():
    assert C.validade_ate(PUB, calendario=('2026-11-20', '2027-03-01')) \
        == PUB + C.VALIDADE_MAX_S


def test_carrega_nao_some_na_segunda_antes_da_liberacao(tmp_path):
    import json
    (tmp_path / 'cot').mkdir()
    doc = {'as_of': '2026-11-17', 'published_at': PUB, 'contratos': {'EUR': {}}}
    (tmp_path / 'cot' / 'cot_semanal.json').write_text(json.dumps(doc))
    assert C.carrega(tmp_path, agora=_t(2026, 11, 30, 9, 0)) is not None
    assert C.carrega(tmp_path, agora=_t(2026, 12, 1, 16, 0)) is None


def test_validade_conta_do_published_at_nao_do_as_of():
    # as_of 17/11 + 8 d = 25/11 (ja vencido); published_at 20/11 segura
    assert C.validade_ate(PUB) > _t(2026, 11, 28)


def test_regra_2x_candidata_so_segunda_e_quarta():
    assert C.liberacao_regra_2x('2026-12-07') == _t(2026, 12, 9)   # seg -> qua
    assert C.liberacao_regra_2x('2026-12-09') == _t(2026, 12, 11)  # qua -> sex
    assert C.liberacao_regra_2x('2026-12-08') is None               # terca
    assert C.liberacao_regra_2x('2026-11-16') is None               # antes da regra


def test_published_at_regra_2x_aceita_com_last_modified_coerente():
    lm = 'Wed, 09 Dec 2026 20:31:00 GMT'
    assert C.published_at('2026-12-07', lm) == _t(2026, 12, 9)
    # Last-Modified incoerente com qualquer candidata: fecha
    assert C.published_at('2026-12-07', 'Mon, 14 Dec 2026 20:31:00 GMT') is None
    assert C.published_at('2026-12-07', None) is None


def test_semanal_tradicional_continua_valendo():
    assert C.published_at('2026-11-17',
                          'Fri, 20 Nov 2026 20:27:45 GMT') == PUB


def test_deve_buscar_considera_quartas_da_regra(tmp_path):
    ag = _t(2026, 12, 9, 17, 0)                    # quarta 17h, sem arquivo
    assert C.deve_buscar(ag, tmp_path) is True
