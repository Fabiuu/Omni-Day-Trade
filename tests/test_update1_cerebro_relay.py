"""Ciclo noturno (#342 motor / #349 painel): montar_status publica as
chaves aditivas cerebro_versao, cerebro_prova e cerebro_troca conforme o
contrato da #342 (docs/ciclo-noturno-painel.md secao 3).

Trava o contrato: (1) cerebro_troca e obrigatorio e NUNCA null - sem
arquivo, arquivo deformado ou falha de leitura vira {'status':
'sem_dados'} (fail-closed), nunca derruba o status; (2) cerebro_versao e
cerebro_prova ficam None enquanto nao houver dado real (a UI nao mostra
a secao, nunca inventa numero); (3) datas sao inteiros UTC validados
(treinado_desde <= treinado_ate <= dados_ate); (4) ultima_troca sai
OMITIDO sem historico e e exigido em 'trocou'/'rollback' - sem historico
valido o estado inteiro e recusado (nunca null solto); (5) a validacao e
a mesma da #342 (build_nightly_contract); (6) cache de 60 s; (7) chaves
aditivas em montar_status.
"""
import json

import engine.application.forex_demo_relay as relay

_ACTIVO = {'id': 'cerebro-a1', 'treinado_desde': 1796774400,
           'treinado_ate': 1796860800, 'dados_ate': 1796864400}
_PROVA = {'data': 1796947200, 'status': 'melhor', 'cobertura': 0.5,
          'estabilidade': 0.1,
          'nova': {'versao': 'cerebro-a2', 'acuracia': 0.5, 'n': 10,
                   'retorno_liquido_por_stake': 0.02},
          'atual': {'versao': 'cerebro-a1', 'acuracia': 0.4, 'n': 10,
                    'retorno_liquido_por_stake': 0.01}}


def _grava(work, estado):
    (work / 'cerebro_nocturno.json').write_text(json.dumps(estado),
                                                encoding='utf-8')


def _status(tmp_path, agora=1797000000):
    relay._CEREBRO_CACHE.clear()
    return relay.montar_status(tmp_path / 'work', utc=lambda: float(agora))


def test_sem_arquivo_troca_sem_dados_nunca_null(tmp_path):
    st = _status(tmp_path)
    assert st['cerebro_troca'] == {'status': 'sem_dados'}
    assert st['cerebro_versao'] is None
    assert st['cerebro_prova'] is None
    assert st['ts_epoch'] == 1797000000  # status segue montado


def test_estado_completo_publica_tres_chaves(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': _ACTIVO, 'proof': _PROVA,
                  'switch': {'status': 'trocou',
                             'ultima_troca': {'versao': 'cerebro-a2',
                                              'data': 1796950000}}})
    st = _status(tmp_path)
    assert st['cerebro_versao'] == dict(_ACTIVO)
    assert st['cerebro_prova'] == _PROVA
    assert st['cerebro_troca'] == {'status': 'trocou',
                                   'ultima_troca': {
                                       'versao': 'cerebro-a2',
                                       'data': 1796950000}}


def test_sem_troca_omite_ultima_troca(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': _ACTIVO, 'proof': _PROVA,
                  'switch': {'status': 'sem_troca'}})
    st = _status(tmp_path)
    assert st['cerebro_troca'] == {'status': 'sem_troca'}
    assert 'ultima_troca' not in st['cerebro_troca']


def test_trocou_sem_historico_recusado_nunca_null_solto(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': _ACTIVO, 'switch': {'status': 'trocou'}})
    st = _status(tmp_path)
    assert st['cerebro_troca'] == {'status': 'sem_dados'}
    assert st['cerebro_versao'] is None


def test_status_null_solto_recusado(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'switch': {'status': None}})
    st = _status(tmp_path)
    assert st['cerebro_troca'] == {'status': 'sem_dados'}


def test_data_nao_utc_recusada(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    ruim = dict(_ACTIVO, treinado_desde='2026-12-10T02:30:00Z')
    _grava(work, {'active': ruim})
    st = _status(tmp_path)
    assert st['cerebro_troca'] == {'status': 'sem_dados'}
    assert st['cerebro_versao'] is None


def test_periodo_invertido_recusado(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    ruim = dict(_ACTIVO, treinado_desde=1796860801)
    _grava(work, {'active': ruim})
    st = _status(tmp_path)
    assert st['cerebro_versao'] is None


def test_chave_desconhecida_no_arquivo_recusada(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': _ACTIVO, 'surpresa': {}})
    st = _status(tmp_path)
    assert st['cerebro_versao'] is None


def test_arquivo_nao_json_recusado_sem_derrubar(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'cerebro_nocturno.json').write_text('{{{', encoding='utf-8')
    st = _status(tmp_path)
    assert st['cerebro_troca'] == {'status': 'sem_dados'}
    assert st['ts_epoch'] == 1797000000


def test_versao_sem_prova_publica_so_versao(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': _ACTIVO, 'switch': {'status': 'sem_troca'}})
    st = _status(tmp_path)
    assert st['cerebro_versao'] == dict(_ACTIVO)
    assert st['cerebro_prova'] is None
    assert st['cerebro_troca'] == {'status': 'sem_troca'}


def test_prova_amostra_insuficiente_metricas_null_nao_inventadas(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    prova = {'data': 1796947200, 'status': 'amostra_insuficiente',
             'cobertura': 0.0, 'estabilidade': None,
             'nova': {'versao': 'cerebro-a2', 'acuracia': None, 'n': 0,
                      'retorno_liquido_por_stake': None},
             'atual': {'versao': 'cerebro-a1', 'acuracia': None, 'n': 0,
                       'retorno_liquido_por_stake': None}}
    _grava(work, {'active': _ACTIVO, 'proof': prova,
                  'switch': {'status': 'sem_troca'}})
    st = _status(tmp_path)
    assert st['cerebro_prova'] == prova
    assert st['cerebro_troca'] == {'status': 'sem_troca'}


def test_cache_60s(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': _ACTIVO, 'switch': {'status': 'sem_troca'}})
    relay._CEREBRO_CACHE.clear()
    um = relay._cerebro_nocturno_cache(work, 1797000000)
    _grava(work, {'switch': {'status': 'sem_dados'}})
    dois = relay._cerebro_nocturno_cache(work, 1797000030)
    assert dois == um  # dentro da janela: cache
    tres = relay._cerebro_nocturno_cache(work, 1797000061)
    assert tres['cerebro_troca'] == {'status': 'sem_dados'}
    assert 'cerebro_versao' not in tres
