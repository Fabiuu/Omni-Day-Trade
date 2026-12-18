# issue 228: origem POR LIMITE de perda, em vez da chave global unica
# (ultima escrita ganhava e o runner nao sabia qual comando gravou o
# marcador). Escritores (relay + engrenagem local) gravam
# <chave>_origem junto do pendente; o runner confere a origem do
# proprio limite em REAL, com a global so como fallback de pendente
# legado. Nenhuma ordem, nenhum REAL tocado: real_conta e so o gate.
import json
import urllib.request
from decimal import Decimal
from pathlib import Path

import pytest

from engine.application import forex_demo_relay as relay
from engine.application.forex_demo_stop_server import DemoStopServer
from engine.risk.forex_stake_cfg import cfg_do_env
from engine.risk.manager import RiskLimits, RiskManager
from scripts import aceite_1_live_demo as motor

DIA = 'limite_perda_diaria_usd'
SES = 'limite_perda_sessao_usd'


def _cfg(work):
    return json.loads((Path(work) / 'odt-config.json').read_text())


def _grava(work, cfg):
    Path(work).mkdir(parents=True, exist_ok=True)
    (Path(work) / 'odt-config.json').write_text(json.dumps(cfg))


def _aplica_real(work):
    risk = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True,
                       forex_cfg=cfg_do_env({}))
    res = motor._aplica_limites_pendentes(
        work, risk, real_conta=True, alerta=lambda wr, c: None)
    return res, risk


# --- escritores gravam o marcador do proprio limite ---

def test_relay_grava_origem_por_limite(tmp_path):
    r = relay.executar_comando(tmp_path, 'set_limite_diario',
                               {DIA: '5', 'origem': 'humano'})
    assert r == 'set_limite_diario_pendente'
    cfg = _cfg(tmp_path)
    assert cfg[DIA + '_pendente'] == '5'
    assert cfg[DIA + '_origem'] == 'humano'
    assert SES + '_origem' not in cfg


def test_relay_sem_origem_grava_vazio_explicito(tmp_path):
    # marcador velho do mesmo limite nunca autoriza pendente novo
    _grava(tmp_path, {DIA + '_origem': 'humano', 'origem': 'humano'})
    r = relay.executar_comando(tmp_path, 'set_limite_diario', {DIA: '5'})
    assert r == 'set_limite_diario_pendente'
    assert _cfg(tmp_path)[DIA + '_origem'] == ''


@pytest.fixture()
def servidor(tmp_path):
    srv = DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                         stop_file=tmp_path / 'STOP_DONO').start()
    yield srv, tmp_path
    srv.stop()


def _post(port, corpo):
    req = urllib.request.Request(
        'http://127.0.0.1:%d/forex/demo/limite' % port, method='POST',
        data=json.dumps(corpo).encode(),
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=5) as res:
        return res.status, json.loads(res.read())


def test_engrenagem_local_grava_origem_por_limite(servidor):
    srv, tmp_path = servidor
    status, _ = _post(srv.port, {'kind': 'set_limite_sessao',
                                 'valor': '7', 'origem': 'humano'})
    assert status == 200
    cfg = _cfg(tmp_path)
    assert cfg[SES + '_pendente'] == '7'
    assert cfg[SES + '_origem'] == 'humano'
    assert DIA + '_origem' not in cfg


def test_engrenagem_local_sem_origem_grava_vazio(servidor):
    srv, tmp_path = servidor
    _grava(tmp_path, {SES + '_origem': 'humano', 'origem': 'humano'})
    status, _ = _post(srv.port, {'kind': 'set_limite_sessao',
                                 'valor': '7'})
    assert status == 200
    assert _cfg(tmp_path)[SES + '_origem'] == ''


# --- runner confere a origem do proprio limite em REAL ---

def test_real_diario_humano_aplica_mesmo_com_global_agente(tmp_path):
    # global = ultima escrita (agente, do outro limite): antes o
    # diario humano era recusado junto
    _grava(tmp_path, {'origem': 'agente',
                      DIA + '_pendente': '5', DIA + '_origem': 'humano',
                      SES + '_pendente': '3', SES + '_origem': 'agente'})
    res, risk = _aplica_real(tmp_path)
    assert res == [(DIA, 'aplicado'), (SES, 'recusado_real_sem_humano')]
    assert risk.forex_cfg.limite_perda_diaria_usd == Decimal('5')
    assert risk.forex_cfg.limite_perda_sessao_usd is None
    cfg = _cfg(tmp_path)
    assert DIA + '_origem' not in cfg and SES + '_origem' not in cfg
    assert DIA + '_pendente' not in cfg and SES + '_pendente' not in cfg


def test_real_diario_agente_recusa_mesmo_com_global_humano(tmp_path):
    # global humano (ultima escrita) nao empresta origem ao diario
    _grava(tmp_path, {'origem': 'humano',
                      DIA + '_pendente': '5', DIA + '_origem': 'agente',
                      SES + '_pendente': '3', SES + '_origem': 'humano'})
    res, risk = _aplica_real(tmp_path)
    assert res == [(DIA, 'recusado_real_sem_humano'), (SES, 'aplicado')]
    assert risk.forex_cfg.limite_perda_diaria_usd is None
    assert risk.forex_cfg.limite_perda_sessao_usd == Decimal('3')


def test_real_origem_vazia_explicita_nao_cai_no_fallback(tmp_path):
    _grava(tmp_path, {'origem': 'humano',
                      DIA + '_pendente': '5', DIA + '_origem': ''})
    res, risk = _aplica_real(tmp_path)
    assert res == [(DIA, 'recusado_real_sem_humano')]
    assert risk.forex_cfg.limite_perda_diaria_usd is None


def test_real_pendente_legado_sem_marcador_usa_global(tmp_path):
    # pendente gravado antes da issue 228: so a chave global existe
    _grava(tmp_path, {'origem': 'humano', DIA + '_pendente': '5'})
    res, risk = _aplica_real(tmp_path)
    assert res == [(DIA, 'aplicado')]
    assert risk.forex_cfg.limite_perda_diaria_usd == Decimal('5')
