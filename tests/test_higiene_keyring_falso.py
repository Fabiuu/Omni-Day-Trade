"""Higiene (pacote 4): testes nunca tocam o Credential Manager real."""
import sys

from engine.application import forex_demo_relay as r


def test_backend_e_o_falso_de_teste():
    assert getattr(sys.modules['keyring.backends.Windows'], '_KEYRING_FALSO_DE_TESTE', False)


def test_vault_getter_sem_injecao_devolve_so_none():
    ler = r._vault_getter()
    assert ler is not None
    for u in ('supabase_url', 'supabase_key', 'hmac_secret'):
        assert ler(u) is None


def test_relay_configurado_com_enabled_e_env_incompleta_e_off():
    assert r.relay_configurado({'ODT_RELAY_ENABLED': '1'}) is None


def test_relay_configurado_vault_injetado_continua_valendo():
    vals = {'supabase_url': 'https://x.test/', 'supabase_key': 'k', 'hmac_secret': 's'}
    cfg = r.relay_configurado({'ODT_RELAY_ENABLED': '1'}, vault=vals.get)
    assert cfg == {'url': 'https://x.test', 'key': 'k', 'segredo': 's'}
