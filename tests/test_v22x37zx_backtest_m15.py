"""v22x37zx: backtest M15 somente leitura (item 6)."""
import json
import random
import subprocess
import sys
from pathlib import Path

from engine.backtest import backtest_m15 as bt
from engine.models import Candle

RAIZ = Path(__file__).resolve().parent.parent


def _velas(n=400, seed=3, sym='frxEURUSD'):
    random.seed(seed)
    p, out = 1.1, []
    for i in range(n):
        o = p
        p = o + random.uniform(-.0015, .0015)
        out.append(Candle(sym, 900, 1_800_000_000 + i * 900, o,
                          max(o, p) + .0003, min(o, p) - .0003, p))
    return out


def test_lado_maioria_e_desempates():
    c = _velas(2)[1]
    assert bt.lado_do_sinal({'rsi_extreme': 1, 'bollinger_touch': 1}, c) == (
        'CALL', 'maioria')
    assert bt.lado_do_sinal({'rsi_extreme': -1}, c) == ('PUT', 'maioria')
    assert bt.lado_do_sinal({'rsi_extreme': 1, 'plus_di_cross': -1}, c)[1] \
        == 'desempate_di'
    assert bt.lado_do_sinal({}, c)[1] == 'desempate_candle'


def test_simula_entrada_na_abertura_e_pnl():
    ops = bt.simula_par('frxEURUSD', _velas(), payout=1.8, stake=2.0)
    assert len(ops) > 100
    v = _velas()
    por_epoch = {c.epoch: c for c in v}
    for o in ops[:50]:
        c = por_epoch[o['epoch']]
        if c.close == c.open:
            assert o['result'] == 'empate' and o['pnl'] == 0.0
            continue
        ganhou = (c.close > c.open) == (o['direction'] == 'CALL')
        assert o['result'] == ('win' if ganhou else 'loss')
        assert o['pnl'] == (1.6 if ganhou else -2.0)


def test_poucas_velas_e_buraco():
    assert bt.simula_par('x', _velas(50)) == []
    v = _velas(400)
    del v[200:205]
    ops = bt.simula_par('frxEURUSD', v)
    assert all(o['epoch'] != v[200].epoch for o in ops)


def test_relatorio_breakeven_por_par_hora_direcao(tmp_path):
    cands = {'frxEURUSD': _velas(), 'frxAUDCAD': _velas(seed=9, sym='frxAUDCAD'),
             'frxVAZIO': _velas(10, sym='frxVAZIO')}
    r = bt.roda(cands, payouts={'frxEURUSD': 1.9})
    assert set(r['par']) == {'frxEURUSD', 'frxAUDCAD'}
    assert r['pares_sem_dados'] == ['frxVAZIO']
    assert abs(r['par']['frxEURUSD']['breakeven'] - 1 / 1.9) < 1e-9
    assert abs(r['par']['frxAUDCAD']['breakeven'] - 1 / 1.75) < 1e-9  # regua 1.75 (ordem registrada 03/12)
    assert r['total']['n'] == sum(v['n'] for v in r['par'].values())
    assert r['total']['n'] == sum(v['n'] for v in r['hora'].values())
    assert set(r['direcao']) <= {'CALL', 'PUT'}
    assert 'LLM' in bt.texto(r) and 'TOTAL' in bt.texto(r)


def test_cli_so_leitura_json_e_nao_cria_arquivos(tmp_path):
    d = tmp_path / 'velas'
    d.mkdir()
    (d / 'frxEURUSD.json').write_text(json.dumps(
        [[c.epoch, c.open, c.high, c.low, c.close] for c in _velas()]))
    antes = sorted(p.name for p in tmp_path.rglob('*'))
    p = subprocess.run([sys.executable, str(RAIZ / 'scripts/backtest_m15.py'),
                        '--candles-dir', str(d), '--json'],
                       capture_output=True, text=True, cwd=str(RAIZ))
    assert p.returncode == 0, p.stderr[-300:]
    assert json.loads(p.stdout)['total']['n'] > 100
    assert sorted(x.name for x in tmp_path.rglob('*')) == antes
