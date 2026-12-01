"""Perfil do launcher liga o relay; sem credenciais fica desligado e seguro."""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.application import forex_demo_relay as r  # noqa: E402
from scripts import launcher_demo_continuo as L  # noqa: E402


def test_perfil_liga_relay():
    assert L._PERFIL_ENV_FIXA.get('ODT_RELAY_ENABLED') == '1'


def test_sem_flag_relay_desligado_mesmo_com_credenciais():
    env = {'SUPABASE_URL': 'http://x', 'SUPABASE_RELAY_KEY': 'k',
           'ODT_RELAY_HMAC_SECRET': 's'}
    assert r.relay_configurado(env, vault=lambda u: None) is None


def test_flag_sem_credenciais_fica_desligado():
    env = {'ODT_RELAY_ENABLED': '1'}
    assert r.relay_configurado(env, vault=lambda u: None) is None
    assert asyncio.run(r.relay_loop('/tmp/x', {'stop': True}, env=env)) == 'disabled'


def test_credenciais_do_cofre_completam_a_config():
    cofre = {'supabase_url': 'http://x/', 'supabase_key': 'k', 'hmac_secret': 's'}
    cfg = r.relay_configurado({'ODT_RELAY_ENABLED': '1'}, vault=cofre.get)
    assert cfg == {'url': 'http://x', 'key': 'k', 'segredo': 's'}


def test_credencial_parcial_nao_liga():
    cofre = {'supabase_url': 'http://x', 'supabase_key': 'k'}
    assert r.relay_configurado({'ODT_RELAY_ENABLED': '1'}, vault=cofre.get) is None
