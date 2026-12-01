"""Guarda do invariante gate por contrato (ligacao 3B, hotfix 4)."""
import pytest

from engine.application.execucao_plano import executar_reservas

R = [{'symbol': 'frxEURUSD', 'proposal_id': 'c1:frxEURUSD', 'stake': 1.0},
     {'symbol': 'frxGBPUSD', 'proposal_id': 'c1:frxGBPUSD', 'stake': 1.0},
     {'symbol': 'frxEURGBP', 'proposal_id': 'c1:frxEURGBP', 'stake': 0.5}]


def test_pausar_entre_1a_e_2a_barra_so_as_seguintes():
    aplicadas = []
    estados = iter([None, 'pausado', 'pausado'])
    out = executar_reservas(R, gate=lambda: next(estados),
                            aplicar=lambda r: aplicadas.append(r['symbol']))
    assert aplicadas == ['frxEURUSD']
    assert [b['reserva']['symbol'] for b in out['bloqueadas']] == ['frxGBPUSD', 'frxEURGBP']
    assert all(b['motivo'] == 'pausado' for b in out['bloqueadas'])
    assert out['executadas'][0]['symbol'] == 'frxEURUSD'
    assert out['gate_chamadas'] == 2


def test_pausar_antes_da_1a_nao_executa_nada():
    aplicadas = []
    out = executar_reservas(R, gate=lambda: 'parado', aplicar=lambda r: aplicadas.append(r))
    assert aplicadas == [] and len(out['bloqueadas']) == 3 and out['gate_chamadas'] == 1


def test_sem_bloqueio_executa_todas_na_ordem():
    aplicadas = []
    out = executar_reservas(R, gate=lambda: None, aplicar=lambda r: aplicadas.append(r['symbol']))
    assert aplicadas == ['frxEURUSD', 'frxGBPUSD', 'frxEURGBP']
    assert out['bloqueadas'] == [] and out['gate_chamadas'] == 3


def test_gate_relido_antes_de_cada_contrato_nunca_em_lote():
    leituras = []
    def gate():
        leituras.append(len(leituras))
        return None
    executar_reservas(R, gate=gate, aplicar=lambda r: None)
    assert leituras == [0, 1, 2]


def test_excecao_do_aplicador_para_o_loop_sem_desfazer_anteriores():
    aplicadas = []
    def aplicar(r):
        if r['symbol'] == 'frxGBPUSD':
            raise RuntimeError('falha_buy')
        aplicadas.append(r['symbol'])
    with pytest.raises(RuntimeError, match='falha_buy'):
        executar_reservas(R, gate=lambda: None, aplicar=aplicar)
    assert aplicadas == ['frxEURUSD']


def test_lista_vazia_nao_chama_gate():
    chamadas = []
    out = executar_reservas([], gate=lambda: chamadas.append(1) or None,
                            aplicar=lambda r: None)
    assert out == {'executadas': [], 'bloqueadas': [], 'gate_chamadas': 0}
    assert chamadas == []


def test_gate_e_aplicar_obrigatorios():
    with pytest.raises(ValueError, match='obrigatorios'):
        executar_reservas(R, gate=None, aplicar=lambda r: None)
