"""Contrato do item 6 rev4 (peso por desempenho): intervalo [0.5, 2.0],
prior equivalente a 30 ops, neutro sem dados. Pina a regra aprovada
(18/11, restaurada 24/11 12:57) contra drift. Validacao da regra
EXISTENTE (beta_weight); exposicao no painel ja vai pelo relay
('agentes_pesos' + bloco 'aprendizado')."""
from engine.data.agent_learning import (PRIOR_OPS, PISO_WEIGHT,
                                        TETO_WEIGHT, beta_weight)


def test_constantes_aprovadas():
    assert (PRIOR_OPS, PISO_WEIGHT, TETO_WEIGHT) == (30, 0.5, 2.0)


def test_intervalo_aprovado_nunca_escapa():
    # o prior nunca solta 100%: 10000/0 chega PERTO do teto (clamp em
    # taxas extremas de amostras pequenas); 0/10000 cai no piso exato
    assert 1.99 < beta_weight(10000, 0) <= 2.0
    assert beta_weight(0, 10000) == 0.5    # piso
    assert 0.5 < beta_weight(0, 3) < 1.0  # amostra pequena: encolhimento segura
    for h in range(0, 40, 7):
        for m in range(0, 40, 7):
            assert 0.5 <= beta_weight(h, m) <= 2.0


def test_sem_dados_neutro_e_lixo_neutro():
    assert beta_weight(0, 0) == 1.0
    for ruim in ((-1, 0), (0, -1), ('3', 0), (True, 0), (0.5, 0)):
        assert beta_weight(*ruim) == 1.0


def test_encolhimento_prior_30():
    # 3/3 acertos com prior 30 em 0.5: longe do teto (encolhimento)
    pequeno = beta_weight(3, 0)
    assert 1.0 < pequeno < 1.2
    # 300/300 acertos: peso perto do teto
    grande = beta_weight(300, 0)
    assert grande > 1.8
    # metade/metade em qualquer volume = neutro
    assert beta_weight(50, 50) == 1.0
