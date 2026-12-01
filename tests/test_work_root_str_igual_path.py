"""Raiz de trabalho vinda do env chega como str: o resultado tem de ser o
mesmo que com Path (bug do aprendizado=null no painel de teste)."""
import json

from engine.application.forex_demo_relay import montar_status
from engine.data.saude_fontes import painel_saude
from engine.storage.forex_demo_state import read_forex_demo_state


def _j(x):
    return json.dumps(x, sort_keys=True, default=str)


def test_montar_status_str_igual_path(tmp_path):
    assert _j(montar_status(str(tmp_path), utc=lambda: 12 * 3600)) == _j(
        montar_status(tmp_path, utc=lambda: 12 * 3600))


def test_painel_saude_str_igual_path(tmp_path):
    assert _j(painel_saude(str(tmp_path), None, agora=1000.0)) == _j(
        painel_saude(tmp_path, None, agora=1000.0))


def _res(f):
    try:
        return _j(f())
    except Exception as e:  # mesmo tipo de erro nas duas formas
        return type(e).__name__


def test_read_forex_demo_state_str_igual_path(tmp_path):
    assert _res(lambda: read_forex_demo_state(str(tmp_path), limit=5)) == _res(
        lambda: read_forex_demo_state(tmp_path, limit=5))
