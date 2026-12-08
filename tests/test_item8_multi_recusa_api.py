"""Item 8 (multi): recusa de API no buy aborta o resto da borda. Reusa o
harness do hotfix5 (FakeLlm aprova 2 pares => borda N=2, caminho multi) SEM
editar o teste antigo. 1o buy recusado -> 2o nao compra, tudo
resolved_no_buy, zero intent aberta, sem HALT."""
import json

import pytest

from test_hotfix5_buy_recusado_api import (_gate_reasons, _intent_states,
                                           _roda_com_buy_erro)


def _motivos(tmp_path):
    return [l.get('gate_reason') for l in _gate_reasons(tmp_path)
            if l.get('gate_reason')]


def _sem_halt(tmp_path):
    return not (tmp_path / 'work' / 'HALT_SISTEMA').exists()


@pytest.mark.asyncio
async def test_recusa_nao_tempo_aborta_o_resto_sem_intent_aberta(
        tmp_path, monkeypatch, capsys):
    code, out = await _roda_com_buy_erro(tmp_path, monkeypatch, capsys,
                                         codigo='InvalidtoBuy')
    assert code == 8, out
    final = json.loads(out)
    assert final['orders_sent'] == 0
    assert _intent_states(tmp_path) == ['resolved_no_buy', 'resolved_no_buy']
    motivos = _motivos(tmp_path)
    assert motivos.count('buy_recusado_api') == 1
    assert 'abortado_por_recusa_api' in motivos
    assert 'dispatch_refused' not in motivos
    assert _sem_halt(tmp_path)


@pytest.mark.asyncio
async def test_invalid_contract_proposal_aborta_por_sessao_invalidada(
        tmp_path, monkeypatch, capsys):
    code, out = await _roda_com_buy_erro(tmp_path, monkeypatch, capsys,
                                         codigo='InvalidContractProposal')
    assert code == 8, out
    assert json.loads(out)['orders_sent'] == 0
    assert _intent_states(tmp_path) == ['resolved_no_buy', 'resolved_no_buy']
    motivos = _motivos(tmp_path)
    assert motivos.count('buy_recusado_api') == 1
    assert 'abortado_por_sessao_invalidada' in motivos
    assert 'dispatch_refused' not in motivos
    assert _sem_halt(tmp_path)


@pytest.mark.asyncio
async def test_dispatch_timing_registra_motivo_e_ordem(
        tmp_path, monkeypatch, capsys):
    await _roda_com_buy_erro(tmp_path, monkeypatch, capsys,
                             codigo='InvalidtoBuy')
    linhas = [l for l in _gate_reasons(tmp_path)
              if l.get('gate_reason') == 'dispatch_timing']
    assert [l['ordem_borda'] for l in linhas] == [0, 1]
    assert all(l['n_borda'] == 2 for l in linhas)
    assert linhas[0]['motivo_guarda'] == 'ok'
    assert linhas[1]['motivo_guarda'] == 'abortado_por_recusa_api'
    assert all(type(l['idade_proposal_s']) in (int, float) for l in linhas)
