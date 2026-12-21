"""Observabilidade do vies de direcao: placar de votos na auditoria.

O replay de campo mostrou PUT concentrando a perda, mas a amostra
pos-corte de sem-quorum nao tinha margem de votos nem confianca
ligaveis a decisao sem reconstruir por horario. Estes testes pinam
o registro do placar CALL/PUT (contagem, soma de confianca, margem
a favor da direcao, voto por papel e voto tecnico) na linha
auditoria_decisao. So observabilidade: nenhuma direcao e barrada,
rebaixada ou promovida por este bloco.
"""
import json

from engine.data.auditoria_decisao import (monta_auditoria_decisao,
                                           resumo_votos_direcao)


def _records():
    return {
        'analyst_technical': {'status': 'available', 'action': 'PUT',
                              'confidence': 0.82},
        'contra': {'status': 'available', 'action': 'PUT',
                   'confidence': 0.45},
        'risk_debate': {'status': 'available', 'action': 'PUT',
                        'confidence': 0.46},
        'timemachine': {'status': 'available', 'action': 'CALL',
                        'confidence': 0.27},
        'analyst_news': {'status': 'abstain', 'action': None,
                         'confidence': None},
        'favor': {'status': 'unavailable', 'action': 'PUT',
                  'confidence': 0.9},
    }


def test_placar_put_margem_e_tecnico_registrados():
    bloco = resumo_votos_direcao(_records(), 'PUT')
    assert bloco['n_put'] == 3
    assert bloco['n_call'] == 1
    assert bloco['margem_votos'] == 2
    assert bloco['soma_confianca_put'] == 1.73
    assert bloco['soma_confianca_call'] == 0.27
    assert bloco['tecnico'] == {'direcao': 'PUT', 'confianca': 0.82}
    # abstencao e indisponivel nao contam como voto
    assert 'analyst_news' not in bloco['por_papel']
    assert 'favor' not in bloco['por_papel']


def test_placar_call_intacto_e_margem_negativa_contra_maioria():
    bloco = resumo_votos_direcao(_records(), 'CALL')
    assert bloco['n_call'] == 1
    assert bloco['n_put'] == 3
    # decisao CALL contra a maioria PUT: margem negativa registrada,
    # sem barrar a direcao (so observabilidade)
    assert bloco['margem_votos'] == -2


def test_sem_voto_ou_invalido_nao_inventa_placar():
    for records in (None, {}, 'lixo', {'x': 'lixo'},
                    {'analyst_technical': {'status': 'abstain'}}):
        bloco = resumo_votos_direcao(records, 'PUT')
        assert bloco['n_call'] == 0
        assert bloco['n_put'] == 0
        assert bloco['margem_votos'] == 0
        assert bloco['tecnico'] is None
    assert resumo_votos_direcao(_records(), None)['margem_votos'] is None
    assert resumo_votos_direcao(_records(), 'HOLD')['margem_votos'] is None


def test_payload_auditoria_carrega_direcao_votos():
    payload = monta_auditoria_decisao(
        symbol='frxEURUSD', direction='PUT', regime='sideways',
        votos=resumo_votos_direcao(_records(), 'PUT'))
    bloco = payload['direcao_votos']
    assert bloco['n_put'] == 3
    assert bloco['n_call'] == 1
    assert bloco['margem_votos'] == 2
    assert bloco['tecnico'] == {'direcao': 'PUT', 'confianca': 0.82}
    assert bloco['por_papel']['contra'] == {
        'direcao': 'PUT', 'confianca': 0.45}
    json.dumps(payload, allow_nan=False, sort_keys=True)


def test_payload_sem_votos_ausencia_explicita_e_margem_recalculada():
    payload = monta_auditoria_decisao(symbol='frxEURUSD',
                                      direction='CALL')
    assert payload['direcao_votos'] == {
        'n_call': None, 'n_put': None, 'n_esperar': None,
        'soma_confianca_call': None,
        'soma_confianca_put': None, 'margem_votos': None,
        'por_papel': {}, 'tecnico': None,
        'sombra_tecnico': {
            'cap_confianca_tecnico': 0.55,
            'confianca_tecnico_capada': None,
            'tecnico_conf_alta': None, 'n_alinhados': 0,
            'confianca_decisao': None,
            'confianca_decisao_cap_tecnico': None,
            'maioria_sem_tecnico': None,
            'diverge_sem_tecnico': None}}
    # margem adulterada no resumo nao grava: recalcula das contagens
    adulterado = dict(resumo_votos_direcao(_records(), 'PUT'),
                      margem_votos=99)
    payload = monta_auditoria_decisao(
        symbol='frxEURUSD', direction='PUT', votos=adulterado)
    assert payload['direcao_votos']['margem_votos'] == 2
    # contagem invalida vira ausencia explicita, nunca numero
    payload = monta_auditoria_decisao(
        symbol='frxEURUSD', direction='PUT',
        votos={'n_call': 'um', 'n_put': 3})
    assert payload['direcao_votos']['n_call'] is None
    assert payload['direcao_votos']['margem_votos'] is None


def test_fiacao_emite_placar_da_selecao_na_linha_de_auditoria():
    import scripts.aceite_1_live_demo as runner
    linhas = []
    runner._emite_auditoria_decisoes_3b(
        lambda **kw: linhas.append(kw),
        selecoes=[{'symbol': 'frxEURUSD', 'direction': 'PUT',
                   'confianca': 0.5, 'regime': 'sideways',
                   'votos': resumo_votos_direcao(_records(), 'PUT')},
                  {'symbol': 'frxGBPUSD', 'direction': 'CALL',
                   'confianca': 0.6}],
        candidatos=[], planos=[], pesos_por_simbolo={},
        cycle_id='borda3b:123', stake_configurado_usd=1.0,
        limite_perda_sessao_usd=None, limite_perda_diaria_usd=None,
        calibrada=False, calibracao_amostra=0, regra20_ativa=False,
        kelly_apto=False)
    put, call = (linha['auditoria']['direcao_votos']
                 for linha in linhas)
    assert put['n_put'] == 3 and put['margem_votos'] == 2
    assert put['tecnico']['direcao'] == 'PUT'
    # selecao sem placar (legado) registra ausencia, nao quebra
    assert call['n_call'] is None and call['margem_votos'] is None


def test_fiacao_selecao_3b_monta_placar_da_coleta():
    # Contrato estrutural: a selecao da borda multi carrega o placar
    # dos records da coleta, no mesmo ponto que ja lia a confianca.
    from pathlib import Path
    fonte = (Path(__file__).resolve().parents[1] / 'scripts'
             / 'aceite_1_live_demo.py').read_text(encoding='utf-8')
    assert "'votos': resumo_votos_direcao(" in fonte
    assert 'votos=sel.get(' in fonte
