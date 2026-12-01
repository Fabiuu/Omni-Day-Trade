"""Guarda do par×hora em sombra no ciclo (ligacao 3B)."""
import pytest

from engine.application.par_hora_sombra_ciclo import (
    atualizar_sombra, marcar_candidatos, ciclo)

AGORA = 1_764_600_000  # segundos epoch; hora BRT derivada no modulo


def _ops(par, n, resultado, lucro):
    # mesmo balde par×hora (mesmo decided_at) para fechar n>=30 no grupo
    return [{'decided_at': AGORA, 'result': resultado,
             'profit': lucro, 'symbol': par, 'direction': 'CALL',
             'confidence': 0.7, 'conta': 'demo', 'origem': 'normal'}
            for _ in range(n)]


def test_atualizar_persiste_tighten_only(tmp_path):
    ops = (_ops('frxEURUSD', 25, 'loss', -1.0) + _ops('frxEURUSD', 5, 'win', 0.82)
           + _ops('frxGBPUSD', 30, 'win', 0.82))
    r1 = atualizar_sombra(str(tmp_path), ops, agora=AGORA)
    chaves = list(r1['estado'].keys())
    assert chaves, r1
    # segunda passada sem sugestao nova NAO remove (tighten-only)
    r2 = atualizar_sombra(str(tmp_path), _ops('frxEURUSD', 30, 'win', 0.82),
                          agora=AGORA + 3600)
    assert set(r2['estado'].keys()) >= set(chaves)


def test_marcar_nunca_remove_nem_recusa(tmp_path):
    ops = _ops('frxEURUSD', 30, 'loss', -1.0) + _ops('frxGBPUSD', 30, 'win', 0.82)
    att = atualizar_sombra(str(tmp_path), ops, agora=AGORA)
    cands = [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8},
             {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.7}]
    marc = marcar_candidatos(cands, att['estado'], agora=AGORA)
    assert len(marc) == 2
    by = {c['symbol']: c for c in marc}
    # EURUSD so tem derrotas -> sem breakeven -> NUNCA bloqueia
    assert 'par_hora_sombra' not in by['frxEURUSD']
    assert 'par_hora_sombra' not in by['frxGBPUSD']


def test_marca_quando_bloqueado(tmp_path):
    perdas = _ops('frxEURUSD', 20, 'loss', -1.0)
    wins = _ops('frxEURUSD', 10, 'win', 0.82)[:10]
    ops = perdas + wins  # 30 liquidadas, acerto 33% << breakeven
    att = atualizar_sombra(str(tmp_path), ops, agora=AGORA)
    assert att['avaliacao']['sugeridos'], att['avaliacao']
    marc = marcar_candidatos(
        [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8}],
        att['estado'], agora=AGORA)
    assert marc[0].get('par_hora_sombra') is True
    # outra hora do dia NAO e marcada
    marc2 = marcar_candidatos(
        [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8}],
        att['estado'], agora=AGORA + 12 * 3600)
    assert 'par_hora_sombra' not in marc2[0]


def test_store_corrompido_fail_closed_nada_marca(tmp_path):
    import os
    os.makedirs(os.path.join(str(tmp_path), 'sombra'))
    with open(os.path.join(str(tmp_path), 'sombra', 'estado.json'), 'w') as f:
        f.write('{corrompido')
    marc = marcar_candidatos(
        [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8}],
        __import__('engine.data.sombra_estado', fromlist=['carregar']).carregar(str(tmp_path)),
        agora=AGORA)
    assert 'par_hora_sombra' not in marc[0]


def test_candidato_invalido_recusa(tmp_path):
    with pytest.raises(ValueError, match='candidato_invalido'):
        marcar_candidatos([{'direction': 'CALL'}], {}, agora=AGORA)


def test_agora_invalido_recusa(tmp_path):
    for a in (0, -1, 'agora', None, True):
        with pytest.raises(ValueError, match='agora_invalido'):
            marcar_candidatos([], {}, agora=a)


def test_ciclo_completo(tmp_path):
    ops = _ops('frxEURUSD', 20, 'loss', -1.0) + _ops('frxEURUSD', 10, 'win', 0.82)
    r = ciclo(str(tmp_path), ops,
              [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8}],
              agora=AGORA)
    assert r['candidatos'][0].get('par_hora_sombra') is True
    assert r['avaliacao']['sugeridos']
