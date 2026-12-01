"""v22x37zd: REAL pelo site (comando assinado, PIN so no cofre do PC)."""
import json
import tempfile
from pathlib import Path

from engine.application import forex_demo_relay as relay
from engine.ops import real_config

SEGREDO = 'segredo-de-teste'
# vetor gerado pelo codigo TS (web/lib/relay-real.ts enfileirar)
ROW_TS = {
    "ts": 1795703904, "nonce": "3ed254fb-5e23-4180-b26b-9ea9ff6a102b",
    "kind": "real_ativar",
    "payload": {"stake_usd": "1.50", "limite_usd": "5",
                "confirmacao_1": "LIGAR REAL",
                "confirmacao_2": "LIGAR REAL", "intencao_ts": 1700000000},
    "sig": "e1851db531cfbe30060fc222622301a3b4a30edbb2d83639ce0c56627038c9bd",
    "ack": False}
PAYLOAD = ROW_TS['payload']


def _work():
    d = Path(tempfile.mkdtemp())
    (d / 'config').mkdir()
    real_config.nova_sessao(d)
    return d


def test_assinatura_do_site_bate_com_o_motor():
    agora = lambda: ROW_TS['ts'] + 5
    assert relay.verificar_comando(SEGREDO, ROW_TS, agora=agora)
    assert not relay.verificar_comando('outro', ROW_TS, agora=agora)
    # replay do nonce e payload adulterado
    assert not relay.verificar_comando(SEGREDO, ROW_TS, agora=agora,
                                       nonces_vistos=[ROW_TS['nonce']])
    adult = dict(ROW_TS, payload=dict(PAYLOAD, stake_usd='9'))
    assert not relay.verificar_comando(SEGREDO, adult, agora=agora)


def test_janela_do_real_e_120s_nao_300s():
    assert relay.verificar_comando(SEGREDO, ROW_TS,
                                   agora=lambda: ROW_TS['ts'] + 119)
    assert not relay.verificar_comando(SEGREDO, ROW_TS,
                                       agora=lambda: ROW_TS['ts'] + 121)


def test_ativa_com_pin_do_cofre_e_registra_clique():
    w = _work()
    r = relay.executar_comando(w, 'real_ativar', PAYLOAD,
                               pin_loader=lambda: 'CR000001')
    assert r == 'real_ativado'
    assert real_config.clique_na_sessao(w)
    cfg = real_config.carregar(w)
    assert cfg['real_stake'] == 1.5 and cfg['real_limite_diario'] == 5.0
    assert cfg['real_account_pin'] == 'CR000001'


def test_sem_pin_no_cofre_nao_ativa():
    w = _work()
    for loader in (lambda: None, lambda: ''):
        r = relay.executar_comando(w, 'real_ativar', PAYLOAD,
                                   pin_loader=loader)
        assert r == 'real_recusado_sem_pin_no_cofre'
    assert not real_config.clique_na_sessao(w)
    assert not real_config.carregar(w).get('real_ativo')


def test_pin_do_payload_e_ignorado():
    w = _work()
    p = dict(PAYLOAD, account_pin='CR999', pin='CR999')
    r = relay.executar_comando(w, 'real_ativar', p,
                               pin_loader=lambda: 'CR000001')
    assert r == 'real_ativado'
    assert real_config.carregar(w)['real_account_pin'] == 'CR000001'


def test_exige_dupla_confirmacao_literal_e_params():
    w = _work()
    ruins = [dict(PAYLOAD, confirmacao_2='ligar real'),
             {k: v for k, v in PAYLOAD.items() if k != 'confirmacao_1'},
             {k: v for k, v in PAYLOAD.items() if k != 'intencao_ts'}]
    for p in ruins:
        assert relay.executar_comando(
            w, 'real_ativar', p, pin_loader=lambda: 'CR1'
        ) == 'real_recusado_sem_confirmacao_dupla'
    for p in (dict(PAYLOAD, stake_usd='0'), dict(PAYLOAD, limite_usd='-1'),
              dict(PAYLOAD, stake_usd=1.5), dict(PAYLOAD, limite_usd='x')):
        assert relay.executar_comando(
            w, 'real_ativar', p, pin_loader=lambda: 'CR1'
        ) == 'real_recusado_parametros'
    assert not real_config.clique_na_sessao(w)


def test_sem_sessao_do_launcher_nao_fica_ativo():
    d = Path(tempfile.mkdtemp())
    (d / 'config').mkdir()
    r = relay.executar_comando(d, 'real_ativar', PAYLOAD,
                               pin_loader=lambda: 'CR1')
    assert r == 'real_recusado_sem_sessao'
    assert not real_config.carregar(d).get('real_ativo')


def test_desativar_derruba_real_e_clique():
    w = _work()
    relay.executar_comando(w, 'real_ativar', PAYLOAD,
                           pin_loader=lambda: 'CR1')
    assert relay.executar_comando(w, 'real_desativar', {}) == 'real_desativado'
    assert not real_config.clique_na_sessao(w)


def test_cofre_indisponivel_e_fail_closed():
    # fora do Windows o SecretStore levanta: _pin_do_cofre vira None
    import sys
    if sys.platform != 'win32':
        assert relay._pin_do_cofre() is None


def test_resultado_do_comando_nao_vaza_pin():
    w = _work()
    r = relay.executar_comando(w, 'real_ativar', PAYLOAD,
                               pin_loader=lambda: 'CR000777')
    assert 'CR000777' not in json.dumps(r)
