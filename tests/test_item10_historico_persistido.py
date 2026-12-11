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
