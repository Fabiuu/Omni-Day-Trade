"""health_alert ligado ao /saude do painel 24/7: alertas novos com cooldown."""
from pathlib import Path

import pytest

from engine.ops.health_alert import HealthAlerter, alertas_novos_de_fontes

NOW = 1_800_000_000.0


def _f(estado):
    return {'estado': estado, 'idade_s': 10, 'erro': None}


def test_falha_alerta_uma_vez_e_respeita_cooldown():
    a = HealthAlerter(cooldown_s=1800.0)
    r1 = alertas_novos_de_fontes(a, {'news': _f('FALHA')}, NOW)
    assert [x['kind'] for x in r1] == ['fonte_news'] and r1[0]['state'] == 'failed'
    assert r1[0]['sent'] is False
    assert alertas_novos_de_fontes(a, {'news': _f('FALHA')}, NOW + 60) == []
    r3 = alertas_novos_de_fontes(a, {'news': _f('ATENCAO')}, NOW + 120)
    assert r3 and r3[0]['state'] == 'degraded'


def test_ok_inicial_e_sem_registro_nao_alertam_e_recuperacao_alerta():
    a = HealthAlerter()
    assert alertas_novos_de_fontes(a, {'x': _f('OK'), 'y': _f('SEM_REGISTRO')}, NOW) == []
    alertas_novos_de_fontes(a, {'x': _f('FALHA')}, NOW + 1)
    rec = alertas_novos_de_fontes(a, {'x': _f('OK')}, NOW + 2)
    assert rec and rec[0]['state'] == 'ok'


def test_tipo_dinamico_so_aceita_prefixo_fonte_e_allowlist_antiga_segue():
    a = HealthAlerter()
    with pytest.raises(ValueError):
        a.prepare('place_order_failed', 'down', NOW)
    with pytest.raises(ValueError):
        a.prepare('fonte_', 'failed', NOW)
    assert a.prepare('engine_down', 'down', NOW) is not None


def test_painel_usa_alertador_no_saude():
    src = Path('engine/api/painel_estatico.py').read_text(encoding='utf-8')
    assert "dados['alertas_novos'] = alertas_novos_de_fontes(" in src
