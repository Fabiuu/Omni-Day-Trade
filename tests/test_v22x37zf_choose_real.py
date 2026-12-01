"""v22x37zf: seletor de conta REAL (so id=PIN, real, USD, ativa, unica)
e demo byte-identico."""
import pytest

from engine.data import deriv_demo_common as c


def _r(aid, t='real', cur='USD', st='active'):
    return dict(account_id=aid, account_type=t, currency=cur, status=st)


def _escolhe(rows, pin, env='real'):
    return c.choose({'data': rows}, pin, env)


def test_real_seleciona_so_o_id_do_pin():
    rows = [_r('CR1'), _r('CR2'), _r('VRTC1', 'demo')]
    assert _escolhe(rows, 'CR1') == 'CR1'
    assert _escolhe(rows, 'CR2') == 'CR2'


@pytest.mark.parametrize('rows', [
    [_r('CR1', cur='EUR')], [_r('CR1', st='inactive')],
    [_r('CR1', 'demo')], [_r('CR2')], [],
    [_r('CR1'), _r('CR1')],                       # duplicada
    [_r('CR1'), _r('CR1', 'demo')],               # conflito de classe
    [_r('CR1', 'demo'), _r('CR1')],               # fora de ordem
])
def test_real_recusa_casos_invalidos(rows):
    with pytest.raises(Exception):
        _escolhe(rows, 'CR1')


def test_real_exige_pin_e_env_valido():
    with pytest.raises(Exception):
        c.choose({'data': [_r('CR1')]}, None, 'real')
    with pytest.raises(Exception):
        c.choose({'data': [_r('CR1')]}, 'CR1', 'staging')


def test_real_recusa_id_com_formato_ruim():
    with pytest.raises(Exception):
        _escolhe([_r('CR 1!')], 'CR 1!')


def test_demo_nao_aceita_conta_real_e_segue_igual():
    rows = [_r('VRTC1', 'demo'), _r('CR1')]
    assert c.choose({'data': rows}, 'VRTC1') == 'VRTC1'
    assert c.choose({'data': rows}, 'VRTC1', 'demo') == 'VRTC1'
    with pytest.raises(Exception):
        c.choose({'data': rows}, 'CR1')           # pin real no modo demo
    assert c.choose({'data': [_r('VRTC1', 'demo')]}) == 'VRTC1'
    with pytest.raises(Exception):
        c.choose({'data': [_r('VRTC1', 'demo'), _r('VRTC2', 'demo')]})
