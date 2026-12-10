"""rede (follow-up da #295): launcher publica rede/rede_desde no
state.json; relay extrai com sanitizacao (ausente/invalido = None,
NUNCA inventado); chaves na lista PGRST204 ate a migration ser
aplicada."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.launcher_demo_continuo import _montar_state_payload, _grava_estado
from tests.test_launcher_demo_continuo import _cfg
from engine.application import forex_demo_relay as r

MSG = 'sem rede, tentando de novo'


def _estado_com_rede(cfg, rede=MSG, desde=1795431900.5):
    _grava_estado(cfg, {'ultimo_terminal': None,
                        'rede': rede, 'rede_desde': desde})


def _state_json(tmp_path, **kw):
    d = {'schema_version': 1, 'ts_epoch': 1795432000,
         'status': 'operando', 'conta': 'DEMO'}
    d.update(kw)
    (tmp_path / 'state.json').write_text(json.dumps(d), encoding='utf-8')


def _status(tmp_path):
    return r.montar_status(tmp_path, utc=lambda: 1795432000.0)


def test_launcher_publica_rede_do_estado(tmp_path):
    cfg = _cfg(tmp_path)
    _estado_com_rede(cfg)
    payload = _montar_state_payload(cfg, agora=lambda: 1795432000.0)
    assert payload['rede'] == MSG
    assert payload['rede_desde'] == 1795431900


def test_launcher_sem_rede_da_none(tmp_path):
    cfg = _cfg(tmp_path)
    payload = _montar_state_payload(cfg, agora=lambda: 1795432000.0)
    assert payload['rede'] is None
    assert payload['rede_desde'] is None


def test_launcher_rede_invalida_nao_inventa(tmp_path):
    cfg = _cfg(tmp_path)
    _estado_com_rede(cfg, rede='outra coisa', desde=-3)
    payload = _montar_state_payload(cfg, agora=lambda: 1795432000.0)
    assert payload['rede'] is None
    assert payload['rede_desde'] is None


def test_relay_publica_rede_do_state_json(tmp_path):
    _state_json(tmp_path, rede=MSG, rede_desde=1795431900)
    st = _status(tmp_path)
    assert st['rede'] == MSG
    assert st['rede_desde'] == 1795431900


def test_relay_ausente_vira_null_nunca_inventado(tmp_path):
    _state_json(tmp_path)
    st = _status(tmp_path)
    assert st['rede'] is None
    assert st['rede_desde'] is None
    st = r.montar_status(tmp_path / 'vazio', utc=lambda: 1795432000.0)
    assert st['rede'] is None
    assert st['rede_desde'] is None


def test_relay_invalido_vira_null(tmp_path):
    _state_json(tmp_path, rede='sem internet', rede_desde='ontem')
    st = _status(tmp_path)
    assert st['rede'] is None
    assert st['rede_desde'] is None


def test_chaves_na_lista_pgrst204():
    assert 'rede' in r._CHAVES_ADITIVAS_SEM_COLUNA
    assert 'rede_desde' in r._CHAVES_ADITIVAS_SEM_COLUNA
