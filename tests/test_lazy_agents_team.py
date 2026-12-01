"""Lazy-load do time de agentes (assistente, default OFF).

O Orchestrator ganha o kwarg aditivo agents_factory: quando agents e None
e a fabrica vem preenchida, build_team so roda no primeiro acesso a
.agents (e uma unica vez). Sem a fabrica, o comportamento e identico ao
de sempre (lista montada no boot).
"""
from engine.orchestrator import Orchestrator


def _fabrica_contadora(chamadas, time):
    def fabrica():
        chamadas.append(1)
        return list(time)
    return fabrica


def test_fabrica_nao_e_chamada_no_init():
    chamadas = []
    orch = Orchestrator(agents_factory=_fabrica_contadora(chamadas, ["agente1"]))
    assert chamadas == []


def test_primeiro_acesso_materializa_e_cacheia():
    chamadas = []
    orch = Orchestrator(agents_factory=_fabrica_contadora(chamadas, ["agente1", "agente2"]))
    assert orch.agents == ["agente1", "agente2"]
    assert len(chamadas) == 1
    # Segundo acesso usa o cache: a fabrica nao roda de novo.
    assert orch.agents == ["agente1", "agente2"]
    assert len(chamadas) == 1


def test_lista_explicita_tem_prioridade_sobre_a_fabrica():
    chamadas = []
    orch = Orchestrator(agents=["fixo"],
                        agents_factory=_fabrica_contadora(chamadas, ["fabricado"]))
    assert orch.agents == ["fixo"]
    assert chamadas == []


def test_setter_substitui_o_time_e_cancela_a_fabrica():
    chamadas = []
    orch = Orchestrator(agents_factory=_fabrica_contadora(chamadas, ["fabricado"]))
    orch.agents = ["trocado"]
    assert orch.agents == ["trocado"]
    assert chamadas == []


def test_sem_fabrica_o_default_e_identico():
    orch = Orchestrator()
    assert orch.agents == []
    orch2 = Orchestrator(agents=["a", "b"])
    assert orch2.agents == ["a", "b"]


def test_fabrica_vazia_materializa_lista_vazia():
    chamadas = []
    orch = Orchestrator(agents_factory=_fabrica_contadora(chamadas, []))
    assert orch.agents == []
    assert len(chamadas) == 1
