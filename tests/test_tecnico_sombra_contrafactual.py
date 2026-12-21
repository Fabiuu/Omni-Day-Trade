"""Sombra contrafactual do papel tecnico na auditoria (item 12).

O replay de campo mediu a confianca do tecnico muito acima do
acerto (media ~0,82 contra ~37% de acerto), mas nenhuma candidata
(cap no limiar metade, maioria sem o tecnico, corte por confianca
alta) provou melhora com amostra e margem suficientes. Estes
testes pinam o registro sombra dessas tres candidatas na linha
auditoria_decisao, para o replay futuro nao depender de ligar
arquivo de votos por horario. So observabilidade: voto, peso,
confianca aplicada, tier e stake nao mudam.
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
    }


def test_sombra_cap_recalcula_confianca_da_decisao():
    sombra = resumo_votos_direcao(_records(), 'PUT')['sombra_tecnico']
    assert sombra['cap_confianca_tecnico'] == 0.55
    assert sombra['confianca_tecnico_capada'] == 0.55
    assert sombra['tecnico_conf_alta'] is False
    assert sombra['n_alinhados'] == 3
    # media dos alinhados, mesma composicao da selecao
    assert sombra['confianca_decisao'] == round(
        (0.82 + 0.45 + 0.46) / 3, 6)
    assert sombra['confianca_decisao_cap_tecnico'] == round(
        (0.55 + 0.45 + 0.46) / 3, 6)
    # maioria sem o tecnico segue PUT: sem divergencia
    assert sombra['maioria_sem_tecnico'] == 'PUT'
    assert sombra['diverge_sem_tecnico'] is False


def test_sombra_divergencia_e_conf_alta_registradas_sem_barrar():
    records = {
        'analyst_technical': {'status': 'available', 'action': 'PUT',
                              'confidence': 0.9},
        'contra': {'status': 'available', 'action': 'CALL',
                   'confidence': 0.5},
        'favor': {'status': 'available', 'action': 'CALL',
                  'confidence': 0.52},
    }
    bloco = resumo_votos_direcao(records, 'PUT')
    sombra = bloco['sombra_tecnico']
    assert sombra['tecnico_conf_alta'] is True
    assert sombra['maioria_sem_tecnico'] == 'CALL'
    assert sombra['diverge_sem_tecnico'] is True
    # so registro: o placar e o voto tecnico seguem intactos
    assert bloco['n_put'] == 1 and bloco['n_call'] == 2
    assert bloco['tecnico'] == {'direcao': 'PUT', 'confianca': 0.9}


def test_sombra_sem_tecnico_ou_sem_alinhado_nao_inventa_numero():
    for records, direction in (
            (None, 'PUT'), ({}, 'CALL'), ('lixo', 'PUT'),
            ({'contra': {'status': 'available', 'action': 'CALL',
                         'confidence': 0.5}}, 'PUT')):
        sombra = resumo_votos_direcao(
            records, direction)['sombra_tecnico']
        assert sombra['confianca_tecnico_capada'] is None
        assert sombra['tecnico_conf_alta'] is None
        assert sombra['confianca_decisao'] is None
        assert sombra['confianca_decisao_cap_tecnico'] is None


def test_sombra_empate_sem_tecnico():
    records = {
        'analyst_technical': {'status': 'available', 'action': 'CALL',
                              'confidence': 0.8},
        'contra': {'status': 'available', 'action': 'PUT',
                   'confidence': 0.5},
        'favor': {'status': 'available', 'action': 'CALL',
                  'confidence': 0.5},
    }
    sombra = resumo_votos_direcao(records, 'CALL')['sombra_tecnico']
    assert sombra['maioria_sem_tecnico'] == 'empate'
    assert sombra['diverge_sem_tecnico'] is True


def test_payload_recalcula_sombra_e_nao_muda_decisao():
    votos = resumo_votos_direcao(_records(), 'PUT')
    votos['sombra_tecnico'] = {'confianca_decisao_cap_tecnico': 0.99,
                               'diverge_sem_tecnico': True}
    payload = monta_auditoria_decisao(
        symbol='frxEURUSD', direction='PUT', regime='sideways',
        confianca_bruta=0.576667, confianca_aplicada=0.576667,
        calibrada=False, calibracao_amostra=0, votos=votos)
    sombra = payload['direcao_votos']['sombra_tecnico']
    # sombra adulterada nao grava: recalculada do placar sanitizado
    assert sombra['confianca_decisao_cap_tecnico'] == round(
        (0.55 + 0.45 + 0.46) / 3, 6)
    assert sombra['diverge_sem_tecnico'] is False
    # confianca aplicada e tier intactos (so observabilidade)
    assert payload['item12_confianca']['aplicada'] == 0.576667
    assert payload['item12_confianca']['tier'] == 'metade'
    json.dumps(payload)  # payload serializavel
