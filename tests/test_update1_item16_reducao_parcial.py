"""Casos de reducao da exposicao, sem alterar a flag do episodio."""
import pytest

from engine.storage import exposicao_moeda
from tests.test_update1_item16_exposicao_moeda import _db_abertas


@pytest.mark.parametrize(
    ('saldo_eur', 'esperado'),
    [(2, (True, None)), (1, (True, None)), (0.5, (False, 'exposicao_moeda'))],
    ids=['reduz', 'zera', 'vira'],
)
def test_ordem_oposta_so_passa_sem_inverter(tmp_path, monkeypatch, saldo_eur, esperado):
    # O runner envia delta unitario; saldo fracionario sintetico exercita
    # a inversao sem introduzir tamanhos de ordem na API de producao.
    db_path = _db_abertas(tmp_path, [])
    monkeypatch.setattr(
        exposicao_moeda, '_mapa_exposicao',
        lambda *_, **__: {'EUR': saldo_eur, 'USD': -saldo_eur},
    )
    assert exposicao_moeda.verifica_exposicao_moeda(
        db_path, 'DEMO', 'frxEURUSD', 'PUT',
    ) == esperado


def test_duas_ordens_abertas_admitem_reducao_parcial(tmp_path):
    abertas = [
        dict(contract_id=i, state='bought', decision_id=i, signal_id=i,
             symbol=symbol, direction='CALL', conta='DEMO')
        for i, symbol in enumerate(('frxEURUSD', 'frxEURGBP'), 1)
    ]
    db_path = _db_abertas(tmp_path, abertas)
    assert exposicao_moeda.verifica_exposicao_moeda(
        db_path, 'DEMO', 'frxEURUSD', 'PUT',
    ) == (True, None)
    assert exposicao_moeda.verifica_exposicao_moeda(
        db_path, 'DEMO', 'frxEURUSD', 'CALL',
    ) == (False, 'exposicao_moeda')


@pytest.mark.parametrize('pendentes, esperado', [
    (1, (True, None)),
    (2, (False, 'exposicao_moeda')),
], ids=['segunda-zera', 'segunda-inverte'])
def test_ordens_opostas_pendentes_contam_na_reserva(tmp_path, pendentes, esperado):
    abertas = [
        dict(contract_id=i, state='bought', decision_id=i, signal_id=i,
             symbol='frxEURUSD', direction='CALL', conta='DEMO')
        for i in (1, 2)
    ]
    intents = [
        dict(contract_id=None, state='intent', decision_id=i, signal_id=i,
             symbol='frxEURUSD', direction='PUT', conta='DEMO')
        for i in range(3, 3 + pendentes)
    ]
    db_path = _db_abertas(tmp_path, abertas + intents)
    # A leitura do relay continua mostrando so as ordens compradas.
    assert exposicao_moeda.exposicao_atual(db_path, 'DEMO') == {'EUR': 2, 'USD': -2}
    assert exposicao_moeda.verifica_exposicao_moeda(
        db_path, 'DEMO', 'frxEURUSD', 'PUT', incluir_intent=True,
    ) == esperado
