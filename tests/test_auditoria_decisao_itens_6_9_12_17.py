"""Registro auditavel por decisao da borda (itens 6, 9, 12 e 17).

Pina o payload puro que o runner grava no cycle-log: peso por papel
com teto/piso e amostra (item 6), stake e limites configurados com
ausencia explicita (item 9), confianca bruta/aplicada com rotulo,
amostra do mapa e tier nos limiares da cadeia (item 12) e delta de
peso por regime provando mudanca (item 17). Valor invalido vira None,
nunca numero inventado, e nenhum identificador entra no payload.
"""
import json

import pytest

from engine.data.auditoria_decisao import (monta_auditoria_decisao,
                                           tier_confianca)
from engine.data.agent_learning import PISO_WEIGHT, TETO_WEIGHT
from engine.risk.stake_cadeia import TIERS


def _payload(**kw):
    base = dict(
        symbol='frxEURUSD', direction='CALL', regime='trend',
        pesos_finais=(('favor', '1.25'), ('contra', '2'), ('analyst', '0.5')),
        pesos_pre_regime=(('favor', '1'), ('contra', '2'),
                          ('analyst', '0.625')),
        amostras={'favor': {'global': (40, 20), 'par': (3, 1)},
                  'contra': {'global': (90, 10), 'par': (0, 0)}},
        versao_pesos='aprendido_par_v1-cerebro',
        stake_configurado_usd=2.5,
        limite_perda_sessao_usd=None,
        limite_perda_diaria_usd=10,
        confianca_bruta=0.7, confianca_aplicada=0.62, calibrada=True,
        calibracao_amostra=140,
        plano={'stake': 1.25, 'sombra': False,
               'motivos': ['base_fixa_usd1', 'tier_metade'],
               'confianca_rotulo': 'calibrada'},
        regra20_ativa=False, kelly_apto=False)
    base.update(kw)
    return monta_auditoria_decisao(**base)


def test_item6_peso_teto_piso_e_amostra_por_papel():
    item6 = _payload()['item6_pesos']
    assert item6['piso'] == PISO_WEIGHT == 0.5
    assert item6['teto'] == TETO_WEIGHT == 2.0
    assert item6['versao'] == 'aprendido_par_v1-cerebro'
    papeis = {p['papel']: p for p in item6['papeis']}
    assert papeis['favor']['peso'] == 1.25
    assert papeis['favor']['no_teto'] is False
    assert papeis['favor']['amostra_global'] == {
        'acertos': 40, 'erros': 20, 'n': 60}
    assert papeis['favor']['amostra_par'] == {
        'acertos': 3, 'erros': 1, 'n': 4}
    assert papeis['contra']['no_teto'] is True
    assert papeis['analyst']['no_piso'] is True
    # papel sem amostra registrada: None explicito, nao zero inventado
    assert papeis['analyst']['amostra_global'] is None
    assert papeis['analyst']['amostra_par'] is None


def test_item17_delta_prova_mudanca_de_peso_por_regime():
    payload = _payload()
    papeis = {p['papel']: p for p in payload['item6_pesos']['papeis']}
    assert papeis['favor']['peso_pre_regime'] == 1.0
    assert papeis['favor']['delta_regime'] == 0.25
    assert papeis['contra']['delta_regime'] == 0.0
    assert papeis['analyst']['delta_regime'] == -0.125
    assert payload['item17_regime'] == {
        'regime': 'trend', 'pesos_mudaram': True,
        'papeis_que_mudaram': ['favor', 'analyst']}


def test_item17_delta_pre_piso_nao_some_com_peso_final_no_piso():
    # Item 17: pre e pos-regime abaixo do piso final 0,90 saem com
    # peso final 0,90 nos dois lados; o delta tem de medir o fator
    # de regime (pos - pre), nao o final-final zerado pelo piso.
    payload = _payload(
        regime='sideways',
        pesos_finais=(('analyst_technical', '0.9'),),
        pesos_pre_regime=(('analyst_technical', '0.85'),),
        pesos_pos_regime=(('analyst_technical', '0.601'),))
    papel = payload['item6_pesos']['papeis'][0]
    assert papel['peso'] == 0.9
    assert papel['peso_pre_regime'] == 0.85
    assert papel['peso_pos_regime'] == 0.601
    assert papel['delta_regime'] == -0.249
    assert payload['item17_regime']['pesos_mudaram'] is True
    assert payload['item17_regime']['papeis_que_mudaram'] == [
        'analyst_technical']


def test_item17_sem_regime_ou_sem_delta_nao_inventa_mudanca():
    payload = _payload(regime=None,
                       pesos_pre_regime=(('favor', '1.25'),
                                         ('contra', '2'),
                                         ('analyst', '0.5')))
    assert payload['regime'] is None
    assert payload['item17_regime']['pesos_mudaram'] is False
    assert payload['item17_regime']['papeis_que_mudaram'] == []


def test_item9_stake_e_limites_configurados_registrados():
    item9 = _payload()['item9_stake']
    assert item9['stake_configurado_usd'] == 2.5
    # limite ausente e registrado como None, nao omitido do payload
    assert 'limite_perda_sessao_usd' in item9
    assert item9['limite_perda_sessao_usd'] is None
    assert item9['limite_perda_diaria_usd'] == 10.0
    assert item9['stake_final_usd'] == 1.25
    assert item9['sombra'] is False
    assert item9['motivos'] == ['base_fixa_usd1', 'tier_metade']
    assert item9['regra20_ativa'] is False
    assert item9['kelly_apto'] is False


def test_item12_confianca_calibrada_e_tier():
    item12 = _payload()['item12_confianca']
    assert item12['bruta'] == 0.7
    assert item12['aplicada'] == 0.62
    assert item12['calibrada'] is True
    assert item12['rotulo'] == 'calibrada'
    assert item12['calibracao_amostra'] == 140
    assert item12['calibracao_min_ops'] == 100
    assert item12['tier'] == 'metade'
    assert item12['multiplicador'] == 0.5
    assert item12['limiares'] == {'cheio': 0.65, 'metade': 0.55}
    assert item12['limiares']['cheio'] == TIERS[0][0]
    assert item12['limiares']['metade'] == TIERS[1][0]


@pytest.mark.parametrize('conf,tier,mult', [
    (1.0, 'cheio', 1.0), (0.65, 'cheio', 1.0), (0.6499, 'metade', 0.5),
    (0.55, 'metade', 0.5), (0.5499, 'abaixo_metade', 0.0),
    (0.0, 'abaixo_metade', 0.0),
])
def test_item12_tier_nos_limiares_exatos(conf, tier, mult):
    resultado = tier_confianca(conf)
    assert resultado['tier'] == tier
    assert resultado['multiplicador'] == mult


def test_item12_bruta_rotulada_quando_sem_mapa():
    item12 = _payload(confianca_aplicada=0.7, calibrada=False,
                      calibracao_amostra=37,
                      plano={'stake': 1.0, 'sombra': False, 'motivos': [],
                             'confianca_rotulo': 'bruta_nao_calibrada'}
                      )['item12_confianca']
    assert item12['calibrada'] is False
    assert item12['rotulo'] == 'bruta_nao_calibrada'
    assert item12['calibracao_amostra'] == 37
    assert item12['tier'] == 'cheio'


def test_recusado_sem_plano_mantem_blocos_e_stake_final_none():
    payload = _payload(plano=None)
    assert payload['item9_stake']['stake_final_usd'] is None
    assert payload['item9_stake']['sombra'] is None
    assert payload['item9_stake']['stake_configurado_usd'] == 2.5
    assert payload['item12_confianca']['tier'] == 'metade'
    assert payload['item6_pesos']['papeis']


def test_invalido_vira_none_e_nunca_levanta():
    payload = monta_auditoria_decisao(
        symbol='par com espaco!', direction='LADO', regime='inventado',
        pesos_finais=(('Favor!', 'lixo'), ('favor', float('nan')),
                      'quebrado', ('contra', True)),
        pesos_pre_regime='lixo',
        amostras={'favor': {'global': (-1, 2), 'par': 'lixo'}},
        versao_pesos='versao com espaco',
        stake_configurado_usd=-1, limite_perda_diaria_usd=float('inf'),
        confianca_bruta=1.5, confianca_aplicada='alta', calibrada='sim',
        calibracao_amostra=-3,
        plano={'stake': 'muito', 'sombra': 'nao',
               'motivos': ['ok_motivo', 'motivo com espaco', 7],
               'confianca_rotulo': 'inventado'},
        regra20_ativa='sim', kelly_apto=1)
    assert payload['symbol'] is None
    assert payload['direction'] is None
    assert payload['regime'] is None
    papeis = payload['item6_pesos']['papeis']
    assert [p['papel'] for p in papeis] == ['favor', 'contra']
    assert all(p['peso'] is None for p in papeis)
    assert payload['item6_pesos']['versao'] is None
    assert payload['item9_stake']['stake_configurado_usd'] is None
    assert payload['item9_stake']['limite_perda_diaria_usd'] is None
    assert payload['item9_stake']['motivos'] == ['ok_motivo']
    assert payload['item12_confianca']['bruta'] is None
    assert payload['item12_confianca']['aplicada'] is None
    assert payload['item12_confianca']['tier'] is None
    assert payload['item12_confianca']['rotulo'] is None
    # payload inteiro serializavel sem NaN (contrato do cycle-log)
    json.dumps(payload, allow_nan=False, sort_keys=True)


def test_payload_sem_identificador_de_conta_ou_contrato():
    texto = json.dumps(_payload(), sort_keys=True)
    for proibido in ('contract', 'loginid', 'account', 'token'):
        assert proibido not in texto


def test_fiacao_emite_uma_linha_por_decisao_da_borda():
    import scripts.aceite_1_live_demo as runner
    linhas = []
    runner._emite_auditoria_decisoes_3b(
        lambda **kw: linhas.append(kw),
        selecoes=[{'symbol': 'frxEURUSD', 'direction': 'CALL',
                   'confianca': 0.7, 'regime': 'trend'},
                  {'symbol': 'frxGBPUSD', 'direction': 'PUT',
                   'confianca': 0.5}],
        candidatos=[{'symbol': 'frxEURUSD', 'direction': 'CALL',
                     'confianca': 0.62},
                    {'symbol': 'frxGBPUSD', 'direction': 'PUT',
                     'confianca': 0.5}],
        planos=[{'symbol': 'frxEURUSD', 'direction': 'CALL',
                 'stake': 1.25, 'sombra': False,
                 'motivos': ['base_fixa_usd1', 'tier_metade'],
                 'confianca_rotulo': 'calibrada'}],
        pesos_por_simbolo={'frxEURUSD': {
            'finais': (('favor', '1.25'),),
            'pre_regime': (('favor', '1'),),
            'versao': 'aprendido_par_v1', 'regime': 'trend',
            'amostras': {'favor': {'global': (40, 20), 'par': (3, 1)}}}},
        cycle_id='borda3b:123', stake_configurado_usd=2.5,
        limite_perda_sessao_usd=None, limite_perda_diaria_usd=10.0,
        calibrada=True, calibracao_amostra=140, regra20_ativa=False,
        kelly_apto=False)
    assert [linha['gate_reason'] for linha in linhas] == [
        'auditoria_decisao', 'auditoria_decisao']
    assert all(linha['cycle_id'] == 'borda3b:123' for linha in linhas)
    primeira = linhas[0]['auditoria']
    assert primeira['item17_regime']['pesos_mudaram'] is True
    assert primeira['item12_confianca']['tier'] == 'metade'
    assert primeira['item9_stake']['stake_final_usd'] == 1.25
    # recusada antes do plano: linha existe, stake final None, e o
    # par sem pesos guardados nao inventa papel
    segunda = linhas[1]['auditoria']
    assert segunda['item9_stake']['stake_final_usd'] is None
    assert segunda['item9_stake']['stake_configurado_usd'] == 2.5
    assert segunda['item6_pesos']['papeis'] == []
    assert segunda['item12_confianca']['tier'] == 'abaixo_metade'


def test_item11_ev_payout_duration_no_payload_do_plano():
    payload = _payload(ev=0.36, payout=1.7, duration_s=900)
    assert payload['item11_ev'] == {
        'ev': 0.36, 'payout': 1.7, 'duration_s': 900,
        'motivo_recusa': None}


def test_item11_recusa_ev_registra_motivo_e_coleta():
    payload = _payload(plano=None, ev=None, payout=0.9,
                       duration_s=900,
                       motivo_recusa='ev_payout_invalido')
    assert payload['item11_ev'] == {
        'ev': None, 'payout': 0.9, 'duration_s': 900,
        'motivo_recusa': 'ev_payout_invalido'}
    assert payload['item9_stake']['stake_final_usd'] is None


def test_item11_ausente_ou_invalido_vira_none_explicito():
    assert _payload()['item11_ev'] == {
        'ev': None, 'payout': None, 'duration_s': None,
        'motivo_recusa': None}
    payload = _payload(ev=float('nan'), payout=-1, duration_s='900',
                       motivo_recusa='motivo com espaco')
    assert payload['item11_ev'] == {
        'ev': None, 'payout': None, 'duration_s': None,
        'motivo_recusa': None}
    json.dumps(payload, allow_nan=False, sort_keys=True)


def test_fiacao_item11_plano_e_recusa_ev_nas_linhas():
    import scripts.aceite_1_live_demo as runner
    linhas = []
    runner._emite_auditoria_decisoes_3b(
        lambda **kw: linhas.append(kw),
        selecoes=[{'symbol': 'frxEURUSD', 'direction': 'CALL',
                   'confianca': 0.8, 'payout': 1.7, 'duration_s': 900},
                  {'symbol': 'frxGBPUSD', 'direction': 'PUT',
                   'confianca': 0.5, 'payout': 0.9, 'duration_s': 900}],
        candidatos=[{'symbol': 'frxEURUSD', 'direction': 'CALL',
                     'confianca': 0.8, 'payout': 1.7,
                     'duration_s': 900},
                    {'symbol': 'frxGBPUSD', 'direction': 'PUT',
                     'confianca': 0.5, 'payout': 0.9,
                     'duration_s': 900}],
        planos=[{'symbol': 'frxEURUSD', 'direction': 'CALL',
                 'stake': 1.0, 'sombra': False,
                 'motivos': ['base_fixa_usd1'],
                 'confianca_rotulo': 'calibrada',
                 'ev': 0.36, 'payout': 1.7, 'duration_s': 900}],
        recusados=[{'symbol': 'frxGBPUSD', 'direction': 'PUT',
                    'confianca': 0.5,
                    'motivo': 'ev_payout_invalido'}],
        pesos_por_simbolo={}, cycle_id='borda3b:123',
        stake_configurado_usd=1.0, limite_perda_sessao_usd=None,
        limite_perda_diaria_usd=None, calibrada=True,
        calibracao_amostra=140, regra20_ativa=False,
        kelly_apto=False)
    assert linhas[0]['auditoria']['item11_ev'] == {
        'ev': 0.36, 'payout': 1.7, 'duration_s': 900,
        'motivo_recusa': None}
    # Recusada EV: sem plano, mas motivo e coleta cotada registrados.
    assert linhas[1]['auditoria']['item11_ev'] == {
        'ev': None, 'payout': 0.9, 'duration_s': 900,
        'motivo_recusa': 'ev_payout_invalido'}
    assert linhas[1]['auditoria']['item9_stake'][
        'stake_final_usd'] is None


def test_fiacao_falha_de_registro_nao_derruba_a_borda():
    import scripts.aceite_1_live_demo as runner
    linhas = []

    def log_cycle(**kw):
        if kw.get('gate_reason') == 'auditoria_decisao':
            raise RuntimeError('disco')
        linhas.append(kw)

    runner._emite_auditoria_decisoes_3b(
        log_cycle,
        selecoes=[{'symbol': 'frxEURUSD', 'direction': 'CALL',
                   'confianca': 0.7}],
        candidatos=[], planos=[], pesos_por_simbolo={},
        cycle_id='borda3b:123', stake_configurado_usd=1.0,
        limite_perda_sessao_usd=None, limite_perda_diaria_usd=None,
        calibrada=False, calibracao_amostra=0, regra20_ativa=False,
        kelly_apto=False)
    assert linhas == [{'symbol': 'frxEURUSD',
                       'gate_reason': 'auditoria_decisao_falhou',
                       'cycle_id': 'borda3b:123',
                       'error_class': 'RuntimeError'}]


def test_fiacao_allowlist_e_emissao_so_na_borda_multi():
    # Contrato estrutural: o campo auditoria so passa no evento novo
    # (legado byte-identico), a guarda de pesos so roda no multi-par
    # e a emissao fica depois da orquestracao 3B no runner.
    from pathlib import Path
    fonte = (Path(__file__).resolve().parents[1] / 'scripts'
             / 'aceite_1_live_demo.py').read_text(encoding='utf-8')
    assert "'auditoria'," in fonte
    assert 'if _multi_par_ativo:\n                        _auditoria_pesos[symbol]' in fonte
    assert fonte.index('_out_3b = await executar_borda_async(') < \
        fonte.index('_emite_auditoria_decisoes_3b(\n                        log_cycle')
