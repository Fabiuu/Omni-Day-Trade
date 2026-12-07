# item 9: limites de perda manuais (sessao + diario) pelo painel.
# Canal: comando assinado set_limite_diario / set_limite_sessao no relay
# (mesmo padrao do set_stake). DEMO muda direto; REAL so por clique
# humano (origem 'humano'), verificado no relay, nao so na UI.
# Sessao e diario sao mutuamente exclusivos (o motor recusa os dois
# juntos); o relay recusa o segundo enquanto o outro estiver ativo ou
# pendente. String vazia "" = limpar (desligar).
import json

import pytest

from engine.application import forex_demo_relay as relay
from engine.ops import real_config


def _real_ativo(w):
    (w / 'config').mkdir(exist_ok=True)
    real_config.ativar(1.5, 5, 'CR000001', root=w)
    assert real_config.ativo_e_valido(real_config.carregar(w))


# --- allowlist: comando assinado ---

def test_verificar_comando_aceita_limites_assinados():
    segredo = 's' * 16
    for kind, chave in (('set_limite_diario', 'limite_perda_diaria_usd'),
                        ('set_limite_sessao', 'limite_perda_sessao_usd')):
        payload = {chave: '10'}
        sig = relay.assinar_comando(segredo, 1000, 'n1', kind, payload)
        row = dict(ts=1000, nonce='n1', kind=kind, payload=payload, sig=sig)
        assert relay.verificar_comando(segredo, row, agora=lambda: 1000)
        assert not relay.verificar_comando('x' * 16, row, agora=lambda: 1000)
    row_ruim = dict(ts=1000, nonce='n1', kind='set_limite_diario_evil',
                    payload={'limite_perda_diaria_usd': '10'}, sig='x' * 64)
    assert not relay.verificar_comando(segredo, row_ruim, agora=lambda: 1000)


# --- executar_comando: grava pendente + origem ---

def test_executar_set_limite_diario_grava_pendente_e_origem(tmp_path):
    r = relay.executar_comando(tmp_path, 'set_limite_diario',
                               {'limite_perda_diaria_usd': '10',
                                'origem': 'humano'})
    assert r == 'set_limite_diario_pendente'
    cfg = json.loads((tmp_path / 'odt-config.json').read_text())
    assert cfg['limite_perda_diaria_usd_pendente'] == '10'
    assert cfg['origem'] == 'humano'
    assert 'limite_perda_diaria_usd' not in cfg  # so vira ativo no runner


def test_executar_set_limite_sessao_grava_pendente_e_origem(tmp_path):
    r = relay.executar_comando(tmp_path, 'set_limite_sessao',
                               {'limite_perda_sessao_usd': '5.50',
                                'origem': 'humano'})
    assert r == 'set_limite_sessao_pendente'
    cfg = json.loads((tmp_path / 'odt-config.json').read_text())
    assert cfg['limite_perda_sessao_usd_pendente'] == '5.50'
    assert cfg['origem'] == 'humano'


def test_executar_set_limite_vazio_limpa(tmp_path):
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'limite_perda_diaria_usd': '10'}))
    r = relay.executar_comando(tmp_path, 'set_limite_diario',
                               {'limite_perda_diaria_usd': '',
                                'origem': 'humano'})
    assert r == 'set_limite_diario_pendente'
    cfg = json.loads((tmp_path / 'odt-config.json').read_text())
    assert cfg['limite_perda_diaria_usd_pendente'] == ''
    assert cfg['limite_perda_diaria_usd'] == '10'  # ativo so some no runner


@pytest.mark.parametrize('payload', [
    {'limite_perda_diaria_usd': '0'}, {'limite_perda_diaria_usd': '-3'},
    {'limite_perda_diaria_usd': '1.005'},
    {'limite_perda_diaria_usd': 2.5},
    {'limite_perda_diaria_usd': '1;DROP'}, {}, {'x': '1'}])
def test_executar_set_limite_diario_recusa_formato(tmp_path, payload):
    r = relay.executar_comando(tmp_path, 'set_limite_diario', payload)
    assert r == 'set_limite_diario_recusado_formato'
    assert not (tmp_path / 'odt-config.json').exists()


@pytest.mark.parametrize('payload', [
    {'limite_perda_sessao_usd': '0'}, {'limite_perda_sessao_usd': 'abc'},
    {'limite_perda_sessao_usd': 7}, {}])
def test_executar_set_limite_sessao_recusa_formato(tmp_path, payload):
    r = relay.executar_comando(tmp_path, 'set_limite_sessao', payload)
    assert r == 'set_limite_sessao_recusado_formato'
    assert not (tmp_path / 'odt-config.json').exists()


# --- exclusividade: sessao x diario ---

def test_exclusividade_diario_ativo_bloqueia_sessao(tmp_path):
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'limite_perda_diaria_usd': '10'}))
    r = relay.executar_comando(tmp_path, 'set_limite_sessao',
                               {'limite_perda_sessao_usd': '5',
                                'origem': 'humano'})
    assert r == 'set_limite_sessao_recusado_exclusividade'
    cfg = json.loads((tmp_path / 'odt-config.json').read_text())
    assert 'limite_perda_sessao_usd_pendente' not in cfg


def test_exclusividade_sessao_ativa_bloqueia_diario(tmp_path):
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'limite_perda_sessao_usd': '5'}))
    r = relay.executar_comando(tmp_path, 'set_limite_diario',
                               {'limite_perda_diaria_usd': '10',
                                'origem': 'humano'})
    assert r == 'set_limite_diario_recusado_exclusividade'
    cfg = json.loads((tmp_path / 'odt-config.json').read_text())
    assert 'limite_perda_diaria_usd_pendente' not in cfg


def test_exclusividade_pendente_tambem_bloqueia(tmp_path):
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'limite_perda_diaria_usd_pendente': '10'}))
    r = relay.executar_comando(tmp_path, 'set_limite_sessao',
                               {'limite_perda_sessao_usd': '5',
                                'origem': 'humano'})
    assert r == 'set_limite_sessao_recusado_exclusividade'


def test_limpar_nao_e_bloqueado_pela_exclusividade(tmp_path):
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'limite_perda_sessao_usd': '5'}))
    r = relay.executar_comando(tmp_path, 'set_limite_diario',
                               {'limite_perda_diaria_usd': '',
                                'origem': 'humano'})
    assert r == 'set_limite_diario_pendente'
    cfg = json.loads((tmp_path / 'odt-config.json').read_text())
    assert cfg['limite_perda_diaria_usd_pendente'] == ''


# --- REAL: so clique humano ---

@pytest.mark.parametrize('origem', [None, 'agente', 'automacao', ''])
def test_real_ativo_sem_origem_humano_recusa(tmp_path, origem):
    _real_ativo(tmp_path)
    payload = {'limite_perda_diaria_usd': '10'}
    if origem is not None:
        payload['origem'] = origem
    r = relay.executar_comando(tmp_path, 'set_limite_diario', payload)
    assert r == 'set_limite_diario_recusado_real_sem_humano'
    assert not (tmp_path / 'odt-config.json').exists()


def test_real_ativo_com_origem_humano_aceita(tmp_path):
    _real_ativo(tmp_path)
    r = relay.executar_comando(tmp_path, 'set_limite_sessao',
                               {'limite_perda_sessao_usd': '5',
                                'origem': 'humano'})
    assert r == 'set_limite_sessao_pendente'
    cfg = json.loads((tmp_path / 'odt-config.json').read_text())
    assert cfg['limite_perda_sessao_usd_pendente'] == '5'


def test_demo_sem_origem_aceita(tmp_path):
    r = relay.executar_comando(tmp_path, 'set_limite_diario',
                               {'limite_perda_diaria_usd': '10'})
    assert r == 'set_limite_diario_pendente'


# --- montar_status: publica limites + real_ativo ---

def test_montar_status_expoe_limites_e_real_ativo(tmp_path):
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'limite_perda_diaria_usd': '10',
         'limite_perda_diaria_usd_pendente': '20',
         'limite_perda_sessao_usd': '5'}))
    st = relay.montar_status(tmp_path, utc=lambda: 1000)
    assert st['limite_perda_diaria_usd'] == '10'
    assert st['limite_perda_diaria_usd_pendente'] == '20'
    assert st['limite_perda_sessao_usd'] == '5'
    assert st['limite_perda_sessao_usd_pendente'] is None
    assert st['real_ativo'] is False


def test_montar_status_real_ativo_verdadeiro(tmp_path):
    _real_ativo(tmp_path)
    st = relay.montar_status(tmp_path, utc=lambda: 1000)
    assert st['real_ativo'] is True


def test_montar_status_sem_config_limites_none(tmp_path):
    st = relay.montar_status(tmp_path, utc=lambda: 1000)
    assert st['limite_perda_diaria_usd'] is None
    assert st['limite_perda_diaria_usd_pendente'] is None
    assert st['limite_perda_sessao_usd'] is None
    assert st['limite_perda_sessao_usd_pendente'] is None
    assert st['real_ativo'] is False


def test_montar_status_limite_invalido_nao_publica(tmp_path):
    (tmp_path / 'odt-config.json').write_text(json.dumps(
        {'limite_perda_diaria_usd': '0',
         'limite_perda_diaria_usd_pendente': 'abc',
         'limite_perda_sessao_usd': 5}))
    st = relay.montar_status(tmp_path, utc=lambda: 1000)
    assert st['limite_perda_diaria_usd'] is None
    assert st['limite_perda_diaria_usd_pendente'] is None
    assert st['limite_perda_sessao_usd'] is None
