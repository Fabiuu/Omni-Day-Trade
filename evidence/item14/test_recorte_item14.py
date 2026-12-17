import itertools
import json
import os
from collections import Counter
from pathlib import Path

import pytest

from engine.application.candidatos_borda import montar_candidatos
from engine.application.dispatch_multi_ciclo import executar_borda_async


def signal(pair, conf, regime, direction='CALL'):
    return dict(symbol='frx'+pair, confianca=conf, regime=regime, direction=direction)


async def play(signals, max_pares=3):
    regs, applied, gates = [], [], []
    def gate():
        gates.append(1)
    async def apply(ref):
        applied.append(ref['symbol'])
    candidates = montar_candidatos(signals, mapa=None)
    # Item 14 sob a regra 20 LIGADA (padrao desligada compra o fraco).
    output = await executar_borda_async(**candidates, ativos=[], cycle_id='item14:offline',
        max_pares=max_pares, gate=gate, aplicar=apply, registrar_sombra=regs.append,
        regra20_ativa=True)
    assert regs == output['sombras']
    assert applied == [r['symbol'] for r in output['reservas']]
    assert len(gates) == len(applied)
    assert not set(applied).intersection(s['symbol'] for s in regs)
    return output


@pytest.mark.asyncio
async def test_contagem_pareada_de_sombra_e_entradas_validas(tmp_path):
    rows = {}
    for regime in 'sideways', 'trend':
        counts = Counter()
        for conf in range(101):
            row = await play([signal('EURUSD', conf/100, regime)])
            other = await play([signal('EURUSD', conf/100, None)])
            counts['sinais'] += 1
            counts['sombra'] += len(row['sombras'])
            counts['sombra_regra14'] += sum('mercado_lateral_sombra' in s['motivos'] for s in row['sombras'])
            counts['aplica_fake'] += len(row['reservas'])
            assert not row['recusados']
            if regime == 'trend':
                assert row == other
        rows[regime] = counts
    assert rows == {
        'sideways': dict(sinais=101, sombra=65, sombra_regra14=10, aplica_fake=36),
        'trend': dict(sinais=101, sombra=55, sombra_regra14=0, aplica_fake=46),
    }
    saida = Path(os.environ.get('ODT_MATRIX14_OUT') or tmp_path / 'matriz-item14.json')
    saida.write_text(json.dumps(rows, indent=2) + '\n', encoding='utf-8')


@pytest.mark.asyncio
async def test_controle_misto_tendencia_sem_disputa_de_perna_ou_teto():
    strong = signal('GBPJPY', 0.80, 'trend')
    medium = signal('AUDCAD', 0.55, 'trend')
    thin = signal('EURUSD', 0.64, 'sideways')
    control = await play([strong, medium])
    for ordering in itertools.permutations([strong, medium, thin]):
        mixed = await play(list(ordering))
        assert mixed['reservas'] == control['reservas']
        assert [s['symbol'] for s in mixed['sombras']] == ['frxEURUSD']
        assert not mixed['recusados']


@pytest.mark.asyncio
@pytest.mark.parametrize(('blocked', 'lateral', 'others'), [
    ('EURCHF', 'EURUSD', [('GBPJPY', .80)]),
    ('AUDCAD', 'EURCHF', [('GBPJPY', .82), ('NZDUSD', .80)]),
], ids=['perna', 'teto-3'])
async def test_sombra_lateral_nao_bloqueia_tendencial_valido(blocked, lateral, others):
    signals = [signal(pair, conf, 'trend') for pair, conf in others]
    signals.append(signal(blocked, .55, 'trend'))
    control = await play(signals)
    contested = await play([*signals, signal(lateral, .64, 'sideways')])
    target = 'frx'+blocked
    assert target in {r['symbol'] for r in control['reservas']}
    assert [s['symbol'] for s in contested['sombras']] == ['frx'+lateral]
    assert target in {r['symbol'] for r in contested['reservas']}, contested['recusados']
