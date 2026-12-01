"""Guardas da persistencia do estado de sombra (regra 20)."""
import json

import pytest

from engine.data import sombra_estado


def test_ausente_corrompido_vira_vazio(tmp_path):
    assert sombra_estado.carregar(tmp_path)['par_hora'] == {}
    p = tmp_path / 'sombra' / 'estado.json'
    p.parent.mkdir(parents=True)
    p.write_text('lixo{{{', encoding='utf-8')
    assert sombra_estado.carregar(tmp_path)['par_hora'] == {}
    p.write_text(json.dumps({'versao': 99, 'par_hora': {'a': 1}}),
                 encoding='utf-8')
    assert sombra_estado.carregar(tmp_path)['par_hora'] == {}


def test_roundtrip_e_atualizado_em(tmp_path):
    est = {'par_hora': {'EURUSD|10': {'sombra': True, 'n': 30}}}
    assert sombra_estado.gravar(tmp_path, est, agora=123) is True
    lido = sombra_estado.carregar(tmp_path)
    assert lido['par_hora']['EURUSD|10']['n'] == 30
    assert lido['atualizado_em'] == 123


def test_gravar_invalido_fail_closed(tmp_path):
    with pytest.raises(ValueError):
        sombra_estado.gravar(tmp_path, {'par_hora': 'nao'}, agora=1)
    with pytest.raises(ValueError):
        sombra_estado.gravar(tmp_path, {'par_hora': {}}, agora='agora')
    with pytest.raises(ValueError):
        sombra_estado.gravar(tmp_path, {'par_hora': {1: {}}}, agora=1)


def test_symlink_proibido(tmp_path):
    import os
    real = tmp_path / 'real'
    real.mkdir()
    link = tmp_path / 'sombra'
    os.symlink(str(real), str(link))
    with pytest.raises(ValueError):
        sombra_estado.gravar(tmp_path, {'par_hora': {}}, agora=1)


def test_fundir_par_hora_tighten_only_persistido(tmp_path):
    sug = [{'chave': 'EURUSD|10', 'par': 'EURUSD', 'hora_brt': 10,
            'n': 30, 'acerto': 0.4, 'breakeven': 0.53, 'base': 'item 3'}]
    est = sombra_estado.fundir_par_hora(tmp_path, sug, agora=100)
    assert est['EURUSD|10']['sombra'] is True
    # segunda avaliacao sem sugestao: bloqueio PERMANECE (tighten-only)
    est2 = sombra_estado.fundir_par_hora(tmp_path, [], agora=200)
    assert 'EURUSD|10' in est2
    lido = sombra_estado.carregar(tmp_path)
    assert lido['par_hora']['EURUSD|10']['bloqueado_em'] == 100
