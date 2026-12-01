"""v22x37f: instrumentacao so de log da queda do feed (escada de pares)."""
import importlib
import re
from pathlib import Path
from types import SimpleNamespace

runner = importlib.import_module('scripts.aceite_1_live_demo')
SRC = Path(runner.__file__).read_text(encoding='utf-8')


def _feed(last_mono, frames=10, nbytes=100):
    return SimpleNamespace(last_mono=last_mono, frames=frames, bytes=nbytes)


def test_pares_parados_e_totais():
    feeds = {'frxEURUSD': _feed(100.0, 5, 50),
             'frxGBPUSD': _feed(195.0, 7, 70),
             'frxAUDCAD': _feed(None, 1, 10)}
    info = runner._diag_pares_feed(feeds, 200.0)
    assert info['feed_idade_pares'] == {'frxEURUSD': 100.0,
                                        'frxAUDCAD': None}
    assert info['feed_conn_frames'] == 13
    assert info['feed_conn_bytes'] == 130


def test_sem_pares_parados_so_totais():
    info = runner._diag_pares_feed({'frxEURUSD': _feed(199.0)}, 200.0)
    assert 'feed_idade_pares' not in info
    assert info['feed_conn_frames'] == 10


def test_simbolo_estranho_ignorado_e_nunca_levanta():
    assert runner._diag_pares_feed({'http://x': _feed(1.0)}, 200.0) == {
        'feed_conn_frames': 0, 'feed_conn_bytes': 0}
    assert runner._diag_pares_feed(None, 1.0)['feed_conn_frames'] == 0
    assert runner._diag_pares_feed({'frxEURUSD': object()}, 1.0) is not None


def test_campos_na_allowlist_e_no_hook_de_queda():
    for campo in ('api_ping_enviados', 'api_pong_ok', 'feed_idade_pares',
                  'feed_conn_frames', 'feed_conn_bytes',
                  'feed_socket_state'):
        assert len(re.findall("'%s'" % campo, SRC)) >= 3, campo
