"""Ciclo noturno (#342 motor / #349 painel): montar_status publica as
chaves aditivas cerebro_versao, cerebro_prova e cerebro_troca conforme o
contrato da #342 (docs/ciclo-noturno-painel.md secao 3).

Decisao do dono: enquanto NAO houver registro valido de versao,
as tres chaves sao OMITIDAS do payload de odt_status - sem null solto e
sem {'status': 'sem_dados'} - e o painel fica oculto.

Trava o contrato: (1) sem arquivo ou com historico vazio, nenhuma das
tres chaves aparece em montar_status e o status segue montado; (2) com
versao valida, as chaves seguem os exemplos da secao 3 do
docs/ciclo-noturno-painel.md (ultima_troca OMITIDA sem historico);
(3) datas sao inteiros UTC validados (treinado_desde <= treinado_ate <=
dados_ate); (4) estado deformado (trocou sem historico, status null
solto, data nao-UTC, periodo invertido, chave desconhecida, JSON
quebrado) e recusado inteiro: omite as tres chaves, nunca derruba o
status; (5) a validacao e a mesma da #342 (build_nightly_contract);
(6) cache de 60 s; (7) chaves aditivas em montar_status.
"""
import json

import engine.application.forex_demo_relay as relay

# Exemplo literal da secao 3 do docs/ciclo-noturno-painel.md.
_ACTIVO = {'id': 'cerebro-20261210-0230', 'treinado_desde': 1796774400,
           'treinado_ate': 1796860800, 'dados_ate': 1796864400}
_PROVA = {'data': 1796947200, 'status': 'melhor', 'cobertura': 0.64,
          'estabilidade': 0.037,
          'nova': {'versao': 'cerebro-nova', 'acuracia': 0.512, 'n': 120,
                   'retorno_liquido_por_stake': 0.028},
          'atual': {'versao': 'cerebro-atual', 'acuracia': 0.520,
                    'n': 120, 'retorno_liquido_por_stake': 0.014}}
_CHAVES = ('cerebro_versao', 'cerebro_prova', 'cerebro_troca')


def _grava(work, estado):
    (work / 'cerebro_nocturno.json').write_text(json.dumps(estado),
                                                encoding='utf-8')


def _status(tmp_path, agora=1797000000):
    relay._CEREBRO_CACHE.clear()
    return relay.montar_status(tmp_path / 'work', utc=lambda: float(agora))


def test_sem_arquivo_omite_as_tres_chaves(tmp_path):
    st = _status(tmp_path)
    for chave in _CHAVES:
        assert chave not in st
    assert st['ts_epoch'] == 1797000000  # status segue montado


def test_historico_vazio_omite_as_tres_chaves(tmp_path):
    # Pedido do dono: historico vazio nao publica nenhuma das tres.
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {})
    st = _status(tmp_path)
    for chave in _CHAVES:
        assert chave not in st
    assert st['ts_epoch'] == 1797000000


def test_versao_valida_sem_troca_payload_da_secao3(tmp_path):
    # Pedido do dono: versao valida sem troca confere com os exemplos da
    # secao 3 do docs/ciclo-noturno-painel.md (ultima_troca omitida).
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': dict(_ACTIVO), 'switch': {'status': 'sem_troca'}})
    st = _status(tmp_path)
    assert st['cerebro_versao'] == {'id': 'cerebro-20261210-0230',
                                    'treinado_desde': 1796774400,
                                    'treinado_ate': 1796860800,
                                    'dados_ate': 1796864400}
    assert st['cerebro_troca'] == {'status': 'sem_troca'}
    assert 'ultima_troca' not in st['cerebro_troca']
    assert 'cerebro_prova' not in st  # sem prova publicada: chave ausente


def test_estado_completo_publica_tres_chaves(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': dict(_ACTIVO), 'proof': _PROVA,
                  'switch': {'status': 'trocou',
                             'ultima_troca': {'versao': 'cerebro-atual',
                                              'data': 1796950000}}})
    st = _status(tmp_path)
    assert st['cerebro_versao'] == dict(_ACTIVO)
    assert st['cerebro_prova'] == _PROVA
    assert st['cerebro_troca'] == {'status': 'trocou',
                                   'ultima_troca': {
                                       'versao': 'cerebro-atual',
                                       'data': 1796950000}}


def test_trocou_sem_historico_recusado_omite_tudo(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': dict(_ACTIVO), 'switch': {'status': 'trocou'}})
    st = _status(tmp_path)
    for chave in _CHAVES:
        assert chave not in st
    assert st['ts_epoch'] == 1797000000


def test_status_null_solto_recusado(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': dict(_ACTIVO), 'switch': {'status': None}})
    st = _status(tmp_path)
    for chave in _CHAVES:
        assert chave not in st


def test_data_nao_utc_recusada(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    ruim = dict(_ACTIVO, treinado_desde='2026-12-10T02:30:00Z')
    _grava(work, {'active': ruim, 'switch': {'status': 'sem_troca'}})
    st = _status(tmp_path)
    for chave in _CHAVES:
        assert chave not in st


def test_periodo_invertido_recusado(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    ruim = dict(_ACTIVO, treinado_desde=1796860801)
    _grava(work, {'active': ruim, 'switch': {'status': 'sem_troca'}})
    st = _status(tmp_path)
    for chave in _CHAVES:
        assert chave not in st


def test_chave_desconhecida_no_arquivo_recusada(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': dict(_ACTIVO), 'surpresa': {}})
    st = _status(tmp_path)
    for chave in _CHAVES:
        assert chave not in st


def test_arquivo_nao_json_recusado_sem_derrubar(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'cerebro_nocturno.json').write_text('{{{', encoding='utf-8')
    st = _status(tmp_path)
    for chave in _CHAVES:
        assert chave not in st
    assert st['ts_epoch'] == 1797000000


def test_prova_amostra_insuficiente_metricas_null_nao_inventadas(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    prova = {'data': 1796947200, 'status': 'amostra_insuficiente',
             'cobertura': 0.0, 'estabilidade': None,
             'nova': {'versao': 'cerebro-nova', 'acuracia': None, 'n': 0,
                      'retorno_liquido_por_stake': None},
             'atual': {'versao': 'cerebro-atual', 'acuracia': None,
                       'n': 0, 'retorno_liquido_por_stake': None}}
    _grava(work, {'active': dict(_ACTIVO), 'proof': prova,
                  'switch': {'status': 'sem_troca'}})
    st = _status(tmp_path)
    assert st['cerebro_prova'] == prova
    assert st['cerebro_troca'] == {'status': 'sem_troca'}


def test_cache_60s(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    _grava(work, {'active': dict(_ACTIVO), 'switch': {'status': 'sem_troca'}})
    relay._CEREBRO_CACHE.clear()
    um = relay._cerebro_nocturno_cache(work, 1797000000)
    _grava(work, {'switch': {'status': 'sem_dados'}})
    dois = relay._cerebro_nocturno_cache(work, 1797000030)
    assert dois == um  # dentro da janela: cache
    tres = relay._cerebro_nocturno_cache(work, 1797000061)
    assert tres == {}  # sem versao valida: as tres chaves sao omitidas
