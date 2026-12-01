"""v22x37ze: pause/unpause assinados pelo site agora executam no PC."""
import tempfile
from pathlib import Path

from engine.application import forex_demo_relay as relay

SEG = 'segredo-de-teste'


def _row(kind, nonce='n1', ts=1000):
    return {'ts': ts, 'nonce': nonce, 'kind': kind, 'payload': {},
            'sig': relay.assinar_comando(SEG, ts, nonce, kind, {})}


def test_pause_e_unpause_assinados_sao_executaveis():
    for k in ('pause', 'unpause'):
        assert relay.verificar_comando(SEG, _row(k), agora=lambda: 1001)


def test_pause_assinatura_ruim_ou_replay_recusados():
    r = _row('pause')
    r['sig'] = 'a' * 64
    assert not relay.verificar_comando(SEG, r, agora=lambda: 1001)
    assert not relay.verificar_comando(SEG, _row('pause'),
                                       agora=lambda: 1001,
                                       nonces_vistos=['n1'])
    assert not relay.verificar_comando(SEG, _row('pause'),
                                       agora=lambda: 1400)


def test_pause_cria_e_unpause_remove_so_a_pausa_normal():
    d = Path(tempfile.mkdtemp())
    assert relay.executar_comando(d, 'pause') == 'paused'
    assert (d / 'PAUSA_NORMAL').exists()
    assert not (d / 'STOP_DONO').exists()
    assert relay.executar_comando(d, 'unpause') == 'resumed'
    assert not (d / 'PAUSA_NORMAL').exists()


def test_unpause_nunca_remove_stop_dono():
    d = Path(tempfile.mkdtemp())
    (d / 'STOP_DONO').write_text('x', encoding='utf-8')
    relay.executar_comando(d, 'unpause')
    assert (d / 'STOP_DONO').exists()
