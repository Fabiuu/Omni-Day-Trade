"""Store de memoria compartilhada entre pares (v22s3)."""
import json
import os

import pytest

from engine.data.pair_memory import count_by_kind, record, recent


def test_record_e_recent_roundtrip(tmp_path):
    d = str(tmp_path)
    record(d, 'frxEURUSD', 'decision', {'rank': 1}, ts_epoch=100.0)
    record(d, 'frxEURUSD', 'trade_open', {'stake': '1.00'}, ts_epoch=101.0)
    ev = recent(d, 'frxEURUSD')
    assert [e['kind'] for e in ev] == ['decision', 'trade_open']
    assert ev[1]['payload']['stake'] == '1.00'
    assert ev[0]['ts'] == 100.0


def test_historico_separado_por_pair(tmp_path):
    d = str(tmp_path)
    record(d, 'frxEURUSD', 'decision', {}, ts_epoch=1.0)
    record(d, 'frxGBPUSD', 'trade_open', {}, ts_epoch=2.0)
    assert [e['kind'] for e in recent(d, 'frxEURUSD')] == ['decision']
    assert [e['kind'] for e in recent(d, 'frxGBPUSD')] == ['trade_open']


def test_simbolo_sanitizado_no_nome_do_arquivo(tmp_path):
    d = str(tmp_path)
    path = record(d, 'frxEUR/USD bad', 'decision', {}, ts_epoch=1.0)
    assert os.path.basename(path) == 'pair-frxEUR_USD_bad.jsonl'
    assert recent(d, 'frxEUR/USD bad') != []


def test_recent_limita_janela_mais_recente(tmp_path):
    d = str(tmp_path)
    for i in range(5):
        record(d, 'frxEURUSD', 'decision', {'i': i}, ts_epoch=float(i))
    ev = recent(d, 'frxEURUSD', n=2)
    assert [e['payload']['i'] for e in ev] == [3, 4]


def test_linha_corrompida_nao_derruba_leitura(tmp_path):
    d = str(tmp_path)
    record(d, 'frxEURUSD', 'decision', {'ok': 1}, ts_epoch=1.0)
    path = os.path.join(d, 'pair-frxEURUSD.jsonl')
    with open(path, 'a', encoding='utf-8') as fh:
        fh.write('{"ts": 2.0, "kind": "decis')
    ev = recent(d, 'frxEURUSD')
    assert len(ev) == 1 and ev[0]['payload']['ok'] == 1


def test_pair_sem_historico_retorna_vazio(tmp_path):
    assert recent(str(tmp_path), 'frxNZDUSD') == []


def test_count_by_kind_para_janelas(tmp_path):
    d = str(tmp_path)
    for i in range(3):
        record(d, 'frxEURUSD', 'trade_open', {}, ts_epoch=float(i))
    record(d, 'frxEURUSD', 'decision', {}, ts_epoch=9.0)
    assert count_by_kind(d, 'frxEURUSD', 'trade_open') == 3


def test_validacoes_de_contrato(tmp_path):
    d = str(tmp_path)
    with pytest.raises(ValueError):
        record(d, ' ', 'decision', {}, ts_epoch=1.0)
    with pytest.raises(ValueError):
        record(d, 'frxEURUSD', '', {}, ts_epoch=1.0)
    with pytest.raises(ValueError):
        record(d, 'frxEURUSD', 'decision', ['nao-dict'], ts_epoch=1.0)


def test_formato_da_linha_e_deterministico(tmp_path):
    d = str(tmp_path)
    record(d, 'frxEURUSD', 'vote', {'b': 2, 'a': 1}, ts_epoch=3.5)
    path = os.path.join(d, 'pair-frxEURUSD.jsonl')
    linha = open(path, encoding='utf-8').read().strip()
    assert linha == json.dumps({'ts': 3.5, 'kind': 'vote',
                                'payload': {'a': 1, 'b': 2}},
                               separators=(',', ':'),
                               ensure_ascii=True, sort_keys=True)


def test_pair_stats_derivado_do_arquivo(tmp_path):
    from engine.data.pair_memory import pair_stats
    d = str(tmp_path)
    for i, win in enumerate([True, True, False, True]):
        record(d, 'frxEURUSD', 'trade_close', {'win': win},
               ts_epoch=float(i))
    record(d, 'frxEURUSD', 'vote', {'agent': 'a1'}, ts_epoch=9.0)
    st = pair_stats(d, 'frxEURUSD')
    assert st['trades'] == 4 and st['wins'] == 3 and st['losses'] == 1
    assert st['hit_rate'] == 0.75
    assert st['last_results'] == [True, True, False, True]
    assert st['votes'] == 1


def test_pair_stats_sem_trades_hit_rate_neutro(tmp_path):
    from engine.data.pair_memory import pair_stats
    st = pair_stats(str(tmp_path), 'frxEURUSD')
    assert st['trades'] == 0 and st['hit_rate'] is None


def test_build_index_agrega_todos_os_pares(tmp_path):
    from engine.data.pair_memory import build_index
    d = str(tmp_path)
    record(d, 'frxEURUSD', 'trade_close', {'win': True}, ts_epoch=1.0)
    record(d, 'frxEURUSD', 'trade_close', {'win': False}, ts_epoch=2.0)
    record(d, 'frxGBPUSD', 'trade_close', {'win': True}, ts_epoch=3.0)
    record(d, 'frxGBPUSD', 'vote', {'agent': 'a1'}, ts_epoch=4.0)
    idx = build_index(d)
    assert set(idx) == {'frxEURUSD', 'frxGBPUSD'}
    assert idx['frxEURUSD']['trades'] == 2
    assert idx['frxEURUSD']['hit_rate'] == 0.5
    assert idx['frxGBPUSD']['hit_rate'] == 1.0
    assert idx['frxGBPUSD']['votes'] == 1


def test_build_index_diretorio_inexistente_e_linha_ruim(tmp_path):
    from engine.data.pair_memory import build_index
    assert build_index(str(tmp_path / 'nada')) == {}
    d = str(tmp_path)
    record(d, 'frxEURUSD', 'trade_close', {'win': True}, ts_epoch=1.0)
    with open(d + '/pair-frxEURUSD.jsonl', 'a', encoding='utf-8') as fh:
        fh.write('{"kind": "trade_cl')
    assert build_index(d)['frxEURUSD']['trades'] == 1
