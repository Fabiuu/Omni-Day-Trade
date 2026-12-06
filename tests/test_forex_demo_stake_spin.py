"""Testes do item 1c: parar o DEMO após 3 recusas seguidas de stake."""

from engine.application.forex_demo_stake_spin import (
    MOTIVO_PARADA_STAKE,
    SpinStakeDemo,
)


def test_tres_recusas_seguidas_param():
    demo = SpinStakeDemo()

    assert demo.recusa() is False
    assert demo.deve_parar is False
    assert demo.recusa() is False
    assert demo.deve_parar is False
    assert demo.recusa() is True
    assert demo.deve_parar is True
    assert demo.contagem == 3


def test_menos_de_tres_nao_para():
    demo = SpinStakeDemo()

    assert demo.recusa() is False
    assert demo.deve_parar is False

    outro_demo = SpinStakeDemo()
    assert outro_demo.recusa() is False
    assert outro_demo.deve_parar is False


def test_neutra_nao_zera():
    demo = SpinStakeDemo()

    assert demo.recusa() is False
    demo.neutra()
    assert demo.recusa() is False
    demo.neutra()
    assert demo.recusa() is True


def test_ciclo_bom_zera():
    demo = SpinStakeDemo()

    assert demo.recusa() is False
    assert demo.recusa() is False
    demo.ciclo_bom()
    assert demo.contagem == 0
    assert demo.recusa() is False
    assert demo.recusa() is False
    assert demo.deve_parar is False
    assert demo.contagem == 2
    assert demo.recusa() is True
    assert demo.deve_parar is True


def test_ciclo_bom_sem_recusa_previa():
    demo = SpinStakeDemo()

    demo.ciclo_bom()

    assert demo.contagem == 0
    assert demo.deve_parar is False


def test_parada_latched():
    demo = SpinStakeDemo()

    demo.recusa()
    demo.recusa()
    assert demo.recusa() is True
    assert demo.deve_parar is True

    demo.ciclo_bom()
    demo.neutra()

    assert demo.deve_parar is True
    assert demo.recusa() is True


def test_motivo_exato():
    assert MOTIVO_PARADA_STAKE == "stake divergente: confira a engrenagem"


def test_sessao_nova_zerada():
    primeira = SpinStakeDemo()
    segunda = SpinStakeDemo()

    primeira.recusa()
    segunda.recusa()

    assert primeira.contagem == 1
    assert segunda.contagem == 1
    assert primeira.deve_parar is False
    assert segunda.deve_parar is False
