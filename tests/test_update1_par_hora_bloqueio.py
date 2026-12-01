"""Guardas do item 3 rev4 (bloqueio par×hora, tighten-only, sombra)."""
import pytest

from engine.data.par_hora_bloqueio import avalia, bloqueado, fundir

REF = 1_800_000_000


def _ops(par, hora_brt, n_win, n_loss):
    # epoch no INICIO da hora BRT pedida (mesmo dia do REF)
    base = REF - ((REF - 3 * 3600) % 86400) + hora_brt * 3600
    return [{'decided_at': base + i, 'result': 'win', 'symbol': par,
             'profit': 0.9} for i in range(n_win)] + \
           [{'decided_at': base + 40 + i, 'result': 'loss', 'symbol': par,
             'profit': -1.0} for i in range(n_loss)]


def test_bloqueia_so_com_30_e_2pp_abaixo():
    # 30 ops, acerto 12/30=0.40; breakeven = 1.0/(0.9+1.0)=~0.526
    r = avalia(_ops('EURUSD', 10, 12, 18))
    assert len(r['sugeridos']) == 1
    s = r['sugeridos'][0]
    assert s['par'] == 'EURUSD' and s['hora_brt'] == 10
    assert 'n>=30' in s['base']


def test_29_ops_nunca_bloqueia():
    r = avalia(_ops('EURUSD', 10, 0, 29))
    assert r['sugeridos'] == []
    assert r['amostra_insuficiente'][0]['n'] == 29


def test_acerto_bom_nao_bloqueia():
    r = avalia(_ops('EURUSD', 10, 25, 5))
    assert r['sugeridos'] == [] and r['avaliados'] == 1


def test_sem_breakeven_estimavel_nao_bloqueia():
    r = avalia(_ops('EURUSD', 10, 30, 0))  # so vitorias: breakeven None
    assert r['sugeridos'] == []
    assert r['sem_breakeven'][0]['n'] == 30


def test_lixo_ignorado():
    r = avalia([None, 'x', {}, {'decided_at': 'ontem'}] + _ops('EURUSD', 10, 1, 29))
    assert len(r['sugeridos']) == 1
    assert avalia(None)['sugeridos'] == []


def test_fundir_tighten_only_nunca_remove():
    est = fundir({}, avalia(_ops('EURUSD', 10, 1, 29))['sugeridos'],
                 agora=REF)
    assert bloqueado(est, 'EURUSD', 10) is True
    assert est['EURUSD|10']['sombra'] is True
    # nova avaliacao sem sugestao NAO remove (afrouxar = so manual)
    est2 = fundir(est, [], agora=REF + 100)
    assert bloqueado(est2, 'EURUSD', 10) is True
    # repetir o mesmo bloqueio nao duplica nem muda
    est3 = fundir(est2, avalia(_ops('EURUSD', 10, 1, 29))['sugeridos'],
                  agora=REF + 200)
    assert est3['EURUSD|10']['bloqueado_em'] == est['EURUSD|10']['bloqueado_em']


def test_fundir_invalido_fail_closed():
    with pytest.raises(ValueError):
        fundir(None, [], agora=REF)
    with pytest.raises(ValueError):
        fundir({}, [], agora='agora')
    assert fundir({}, 'lixo', agora=REF) == {}


def test_bloqueado_leitura_defensiva():
    assert bloqueado(None, 'EURUSD', 10) is False
    assert bloqueado({}, None, 10) is False
    assert bloqueado({}, 'EURUSD', '10') is False
