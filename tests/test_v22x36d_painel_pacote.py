"""v22x36d (decisão registrada, pacote aprovado 09:48): botao PAUSAR/RETOMAR
separado do PARAR TUDO, Diario ao vivo (decisoes com horario/motivo),
previsao de retorno do Tokei (until_epoch) e lucro real por trade.

Regras sagradas preservadas: STOP_DONO so o dono cria/remove e o
resume remoto segue RECUSADO; PAUSA_NORMAL so trava entradas NOVAS
(settlement em curso nunca interrompido); campos ausentes = None,
nunca inventados.
"""
import json
import urllib.error
import urllib.request

import pytest

from engine.application import forex_demo_relay as relay
from engine.application.forex_demo_relay import (
    _valida_tokei,
    executar_comando,
    montar_status,
)
from engine.application.forex_demo_stop_server import DemoStopServer
from engine.agents.forex_context_roles import tokei_context
from engine.data.ff_calendar import FF_CALENDAR_URL


# --- executar_comando: pause/unpause (pausa normal) -------------------

def test_executar_pause_e_unpause(tmp_path):
    assert executar_comando(tmp_path, 'pause') == 'paused'
    assert (tmp_path / 'PAUSA_NORMAL').exists()
    # idempotente
    assert executar_comando(tmp_path, 'pause') == 'paused'
    assert executar_comando(tmp_path, 'unpause') == 'resumed'
    assert not (tmp_path / 'PAUSA_NORMAL').exists()
    # unpause sem arquivo = ok idempotente
    assert executar_comando(tmp_path, 'unpause') == 'resumed'


def test_pausa_nao_toca_stop_dono_e_resume_segue_recusado(tmp_path):
    assert executar_comando(tmp_path, 'stop') == 'stopped'
    assert executar_comando(tmp_path, 'pause') == 'paused'
    assert (tmp_path / 'STOP_DONO').exists()
    assert (tmp_path / 'PAUSA_NORMAL').exists()
    # unpause NUNCA remove o STOP_DONO
    assert executar_comando(tmp_path, 'unpause') == 'resumed'
    assert (tmp_path / 'STOP_DONO').exists()
    assert not (tmp_path / 'PAUSA_NORMAL').exists()
    # resume remoto segue recusado por design
    assert (executar_comando(tmp_path, 'resume')
            == 'resume_recusado_somente_dono')
    assert (tmp_path / 'STOP_DONO').exists()
    with pytest.raises(ValueError):
        executar_comando(tmp_path, 'outro')


# --- _valida_tokei: until_epoch passthrough ---------------------------

def test_valida_tokei_until_epoch():
    out = _valida_tokei({'block_new_entries': True,
                         'reason_code': 'high_impact_news',
                         'enabled': True, 'until_epoch': 1764000000})
    assert out['until_epoch'] == 1764000000


def test_valida_tokei_until_invalido_omitido():
    for ruim in (None, 'agora', -5, 0, True, 1.5):
        out = _valida_tokei({'block_new_entries': False,
                             'reason_code': 'clear', 'enabled': True,
                             'until_epoch': ruim})
        assert 'until_epoch' not in out


# --- tokei_context: until_epoch no ramo abstain ------------------------

def _evento_high(epoch, currency='EUR'):
    return {'title': 'CPI', 'currency': currency, 'impact': 'High',
            'forecast': '1.0', 'previous': '0.9',
            'sourceURL': FF_CALENDAR_URL, 'source': 'forex_factory',
            'epoch': epoch}


def test_tokei_abstain_publica_until_epoch():
    now = 1764000000  # segunda-feira UTC
    # janela: 15 min antes / 30 min depois -> fim = epoch + 30*60
    ctx = tokei_context(enabled=True,
                        events=[_evento_high(now - 60)],
                        symbol='frxEURUSD', as_of_epoch=now,
                        broker_market_open=True,
                        before_min=15, after_min=30)
    assert ctx['block_new_entries'] is True
    assert ctx['reason_code'] == 'high_impact_news'
    assert ctx['until_epoch'] == (now - 60) + 30 * 60


def test_tokei_abstain_until_e_o_maior_fim():
    now = 1764000000
    ctx = tokei_context(enabled=True,
                        events=[_evento_high(now - 60),
                                _evento_high(now + 600, 'USD')],
                        symbol='frxEURUSD', as_of_epoch=now,
                        broker_market_open=True,
                        before_min=15, after_min=30)
    assert ctx['until_epoch'] == (now + 600) + 30 * 60


def test_tokei_sem_bloqueio_sem_until():
    now = 1764000000
    # evento High fora da janela (10h a frente): gate livre, sem until
    ctx = tokei_context(enabled=True,
                        events=[_evento_high(now + 10 * 3600)],
                        symbol='frxEURUSD',
                        as_of_epoch=now, broker_market_open=True,
                        before_min=15, after_min=30)
    assert ctx['block_new_entries'] is False
    assert 'until_epoch' not in ctx


# --- montar_status: Diario ao vivo (decisoes) --------------------------

def _workroot(tmp_path, linhas):
    for nome, rows in linhas.items():
        (tmp_path / nome).write_text(
            ''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
    return tmp_path


def test_montar_status_publica_decisoes(tmp_path):
    root = _workroot(tmp_path, {
        'cycle-log.jsonl': [
            {'symbol': 'frxEURUSD', 'direction': 'CALL', 'approved': True,
             'ts_epoch': 1764000000, 'result': 'win'},
            {'symbol': 'frxGBPUSD', 'approved': False,
             'gate_reason': 'tokei_high_impact', 'ts_epoch': 1764001000},
        ],
    })
    st = montar_status(str(root))
    assert [d['acao'] for d in st['decisoes']] == ['recusa', 'CALL']
    recusa, entrada = st['decisoes']
    assert recusa['ts'] == 1764001000
    assert recusa['symbol'] == 'frxGBPUSD'
    assert recusa['motivo'] == 'tokei_high_impact'
    assert entrada['ts'] == 1764000000


def test_montar_status_decisao_sem_ts_fica_de_fora(tmp_path):
    root = _workroot(tmp_path, {
        'cycle-log.jsonl': [
            {'symbol': 'frxEURUSD', 'direction': 'PUT', 'approved': True},
        ],
    })
    st = montar_status(str(root))
    assert st['decisoes'] == []


def test_montar_status_decisao_marca_overrides_demo(tmp_path):
    root = _workroot(tmp_path, {
        'cycle-log.jsonl': [
            {'symbol': 'frxEURUSD', 'direction': 'CALL', 'approved': True,
             'ts_epoch': 1764000000, 'quorum_forcado': 'sim',
             'payout_abaixo_piso': 'sim'},
        ],
    })
    st = montar_status(str(root))
    motivo = st['decisoes'][0]['motivo']
    assert 'quorum forcado' in motivo
    assert 'payout abaixo do piso' in motivo


def test_montar_status_decisoes_limite_8(tmp_path):
    linhas = [{'symbol': 'frxEURUSD', 'direction': 'CALL',
               'approved': True, 'ts_epoch': 1764000000 + i}
              for i in range(12)]
    root = _workroot(tmp_path, {'cycle-log.jsonl': linhas})
    st = montar_status(str(root))
    assert len(st['decisoes']) == 8
    # mais recente primeiro
    assert st['decisoes'][0]['ts'] == 1764000000 + 11


# --- stop-server: rotas pause/unpause (loopback, arquivo) --------------

def _post(port, path):
    req = urllib.request.Request(
        'http://127.0.0.1:%d%s' % (port, path), method='POST', data=b'')
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_stop_server_pause_unpause(tmp_path):
    srv = DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                         stop_file=tmp_path / 'STOP_DONO').start()
    try:
        status, body = _post(srv.port, '/forex/demo/pause')
        assert status == 200
        assert body['paused'] is True
        assert (tmp_path / 'PAUSA_NORMAL').exists()
        assert not (tmp_path / 'STOP_DONO').exists()
        status, body = _post(srv.port, '/forex/demo/unpause')
        assert status == 200
        assert body['paused'] is False
        assert not (tmp_path / 'PAUSA_NORMAL').exists()
        # unpause idempotente
        status, body = _post(srv.port, '/forex/demo/unpause')
        assert status == 200
    finally:
        srv.stop()
