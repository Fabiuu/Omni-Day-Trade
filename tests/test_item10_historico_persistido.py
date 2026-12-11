from tests.test_fiacao_item3_10_sombra import AGORA, _candidatos, runner
from engine.data import pair_memory


def test_limite_historico_com_memoria_persistida(tmp_path, monkeypatch):
    pino, candidato = 'frxAUDJPY', 'frxEURUSD'
    memoria = tmp_path / 'pair-memory'
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    monkeypatch.setattr(runner, '_candidatos_universo', _candidatos)

    def ordem():
        return runner._ordem_pares_com_fallback(
            [pino, candidato], {}, utc=lambda: float(AGORA), monotonic=lambda: 0.0,
            work_root=tmp_path)

    assert ordem() == [pino, candidato]
    for i in range(29):
        pair_memory.record(memoria, candidato, 'trade_close', {'win': True}, ts_epoch=AGORA - 100 + i)
    assert pair_memory.pair_stats(memoria, candidato)['trades'] == 29
    assert ordem() == [pino, candidato]
    pair_memory.record(memoria, candidato, 'trade_close', {'win': 'true'}, ts_epoch=AGORA - 70)
    assert pair_memory.pair_stats(memoria, candidato)['trades'] == 29
    assert ordem() == [pino, candidato]
    pair_memory.record(memoria, candidato, 'trade_close', {'win': True}, ts_epoch=AGORA - 69)
    assert pair_memory.pair_stats(memoria, candidato)['trades'] == 30
    assert ordem() == [candidato, pino]


def test_contagem_sobrevive_a_novo_processo(tmp_path):
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    programa = '''
import json
import sys
from pathlib import Path
from engine.data import pair_memory
from tests.test_fiacao_item3_10_sombra import AGORA, _candidatos, runner

raiz = Path(sys.argv[1])
primeiro, fim = int(sys.argv[2]), int(sys.argv[3])
pino, candidato = 'frxAUDJPY', 'frxEURUSD'
memoria = raiz / 'pair-memory'
runner._candidatos_universo = _candidatos

def estado():
    ordem = runner._ordem_pares_com_fallback(
        [pino, candidato], {}, utc=lambda: float(AGORA), monotonic=lambda: 0.0,
        work_root=raiz)
    return [pair_memory.pair_stats(memoria, candidato)['trades'], ordem]

antes = estado()
for i in range(primeiro, fim):
    pair_memory.record(memoria, candidato, 'trade_close', {'win': True}, ts_epoch=AGORA - 100 + i)
print(json.dumps([antes, estado()]))
'''
    from scripts.launcher_demo_continuo import _PERFIL_ENV_FIXA
    ambiente = dict(os.environ, ODT_APRENDIZADO_LLM='1', PYTHONHASHSEED='0',
                    PYTHONDONTWRITEBYTECODE='1')
    assert _PERFIL_ENV_FIXA.get('ODT_APRENDIZADO_LLM') == '1'
    raiz_repo = Path(__file__).resolve().parents[1]

    def executar(inicio, fim):
        saida = subprocess.check_output(
            [sys.executable, '-c', programa, str(tmp_path), str(inicio), str(fim)],
            cwd=raiz_repo, env=ambiente, text=True)
        return json.loads(saida)

    antiga = ['frxAUDJPY', 'frxEURUSD']
    assert executar(0, 29) == [[0, antiga], [29, antiga]]
    assert executar(29, 30) == [[29, antiga], [30, antiga[::-1]]]


def test_payout_ainda_pesa_com_historico_qualificado(tmp_path, monkeypatch):
    from decimal import Decimal

    pares = ['frxAUDJPY', 'frxEURUSD']
    memoria = tmp_path / 'pair-memory'
    for par in pares:
        for i in range(30):
            pair_memory.record(memoria, par, 'trade_close', {'win': i < 18},
                               ts_epoch=AGORA - 100 + i)
        assert pair_memory.pair_stats(memoria, par)['trades'] == 30
        assert pair_memory.pair_stats(memoria, par)['hit_rate'] == 0.6
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')

    def ordem(payouts):
        def candidatos(symbols, feeds, *, utc, monotonic):
            return [{'symbol': par, 'payout': Decimal(payouts[par]), 'feed_ok': True}
                    for par in symbols]

        monkeypatch.setattr(runner, '_candidatos_universo', candidatos)
        return runner._ordem_pares_com_fallback(
            pares, {}, utc=lambda: float(AGORA), monotonic=lambda: 0.0,
            work_root=tmp_path)

    assert ordem(dict(zip(pares, ('1.75', '1.95')))) == pares[::-1]
    assert ordem(dict(zip(pares, ('1.95', '1.75')))) == pares
