# v22x37k: o checker do ensaio reconhece os 25 pares do universo forex
# (dry adabd0a2 reprovou SYMBOL_OPERADO_FALHOU para frxAUDCAD porque o
# checker so conhecia os 3 majors). Validacao NAO relaxada: simbolo fora
# do universo continua recusado.
import json

import pytest

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from scripts import check_ensaio1_live_demo as chk


def _work(tmp_path, symbol, n=1):
    w = tmp_path / 'work'
    w.mkdir()
    linhas = [dict(approved=True, gate_reason='dispatch_validated',
                   symbol=symbol, ts_epoch=1) for _ in range(n)]
    (w / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas) + '\n')
    return w


@pytest.mark.parametrize('symbol', sorted(FOREX_UNIVERSE_20261112))
def test_resolve_symbol_aceita_todo_par_do_universo(tmp_path, symbol):
    status, det = chk.resolve_symbol(_work(tmp_path, symbol))
    assert status == 'symbol_ok' and det == [symbol]


def test_resolve_symbol_aceita_r100_e_majors(tmp_path):
    for i, s in enumerate(('R_100', 'frxEURUSD')):
        d = tmp_path / str(i)
        d.mkdir()
        assert chk.resolve_symbol(_work(d, s))[0] == 'symbol_ok'


@pytest.mark.parametrize('symbol', ['frxXXXYYY', 'frxAUDCADX', 'EURUSD',
                                    'R_50', 'frxaudcad'])
def test_resolve_symbol_continua_recusando_fora_do_universo(
        tmp_path, symbol):
    status, det = chk.resolve_symbol(_work(tmp_path, symbol))
    assert status == 'failed' and det == ['dispatch_simbolo_desconhecido']


def test_resolve_symbol_multiplo_e_ausente_seguem_falhando(tmp_path):
    d1 = tmp_path / 'a'
    d1.mkdir()
    assert chk.resolve_symbol(_work(d1, 'frxAUDCAD', n=2))[1] == [
        'dispatch_validated_multiplo']
    d2 = tmp_path / 'b'
    d2.mkdir()
    w = d2 / 'work'
    w.mkdir()
    (w / 'cycle-log.jsonl').write_text('{}\n')
    assert chk.resolve_symbol(w)[1] == ['dispatch_validated_ausente']


def test_escopo_ns_universo_e_forex_r100_sintetico():
    assert chk._escopo_ns('frxAUDCAD') == 'forex'
    assert chk._escopo_ns('frxEURUSD') == 'forex'
    assert chk._escopo_ns('R_100') == 'synthetic_index'
    assert chk._escopo_ns('frxXXXYYY') == 'synthetic_index'
