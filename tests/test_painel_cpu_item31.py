"""Item 31: leitura de status nao pode ler o cycle-log inteiro.

O painel consulta o status em polling e o cycle-log cresce sem
teto; a cauda limitada mantem o custo por chamada proporcional
as linhas pedidas, nao ao tamanho total do arquivo.
"""
import json

from engine.application.forex_demo_relay import _ler_jsonl, montar_status


def _escreve(tmp_path, nome, linhas, trailing=True):
    texto = '\n'.join(linhas) + ('\n' if trailing and linhas else '')
    (tmp_path / nome).write_text(texto, encoding='utf-8')


def test_cauda_devolve_ultimas_linhas_com_bloco_pequeno(tmp_path):
    linhas = [json.dumps({'i': i, 'pad': 'x' * 200}) for i in range(500)]
    _escreve(tmp_path, 'cycle-log.jsonl', linhas)
    assert _ler_jsonl(tmp_path, 'cycle-log.jsonl', 5,
                      _chunk_bytes=64) == linhas[-5:]


def test_cauda_sem_newline_final_e_arquivo_curto(tmp_path):
    _escreve(tmp_path, 'cycle-log.jsonl', ['a', 'b', 'c'], trailing=False)
    assert _ler_jsonl(tmp_path, 'cycle-log.jsonl', 2,
                      _chunk_bytes=2) == ['b', 'c']
    assert _ler_jsonl(tmp_path, 'cycle-log.jsonl', 10) == ['a', 'b', 'c']


def test_cauda_ausente_e_max_invalido(tmp_path):
    assert _ler_jsonl(tmp_path, 'nada.jsonl', 5) == []
    _escreve(tmp_path, 'cycle-log.jsonl', ['a'])
    assert _ler_jsonl(tmp_path, 'cycle-log.jsonl', 0) == []
    assert _ler_jsonl(tmp_path, 'cycle-log.jsonl', -1) == []


def test_status_com_cycle_log_grande_mantem_votos_e_decisoes(tmp_path):
    linhas = [json.dumps({'symbol': 'frxEURUSD', 'pad': 'y' * 500})
              for _ in range(3000)]
    linhas.append(json.dumps({
        'symbol': 'frxGBPUSD', 'ts_epoch': 1700000000,
        'approved': True, 'direction': 'CALL', 'quorum_dir': 5,
        'votes': {'a1': {'action': 'CALL', 'confidence': 0.9}}}))
    _escreve(tmp_path, 'cycle-log.jsonl', linhas)
    status = montar_status(tmp_path)
    assert status['agentes_par'] == 'frxGBPUSD'
    assert status['agentes_quorum_dir'] == 5
    assert status['decisoes']


def test_cache_cauda_invalida_quando_cycle_log_muda(tmp_path):
    linha = {'symbol': 'frxEURUSD', 'ts_epoch': 1700000000,
             'approved': False, 'gate_reason': 'sem_quorum',
             'quorum_dir': 3,
             'votes': {'a1': {'action': 'CALL', 'confidence': 0.6}}}
    _escreve(tmp_path, 'cycle-log.jsonl', [json.dumps(linha)])
    assert montar_status(tmp_path)['agentes_quorum_dir'] == 3
    linha2 = dict(linha, quorum_dir=5)
    with open(tmp_path / 'cycle-log.jsonl', 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(linha2) + '\n')
    assert montar_status(tmp_path)['agentes_quorum_dir'] == 5


def test_cache_ultimo_buy_invalida_com_recibo_novo(tmp_path):
    from engine.application.forex_demo_relay import _ultimo_buy
    ev = tmp_path / 'evidence'
    ev.mkdir()
    recibo = {'receipt': {'buy': {'contract_id': 111,
                                  'purchase_time': 1700000000}}}
    (ev / 'evidence-1.json').write_text(json.dumps(recibo),
                                        encoding='utf-8')
    assert _ultimo_buy(tmp_path)['contract_id'] == 111
    recibo2 = {'receipt': {'buy': {'contract_id': 222,
                                   'purchase_time': 1700000100}}}
    (ev / 'evidence-2.json').write_text(json.dumps(recibo2),
                                        encoding='utf-8')
    assert _ultimo_buy(tmp_path)['contract_id'] == 222


def test_cache_export_votos_e_tail_invalidam(tmp_path):
    from engine.storage.continuo_status import (_export_votos,
                                                _tail_linhas)
    votos = {'cycle_id': 'c1', 'votes': {'a1': {'action': 'CALL'}}}
    _escreve(tmp_path, 'votes-2026-01-01.jsonl', [json.dumps(votos)])
    assert _export_votos(tmp_path)['c1']['votes']
    votos2 = {'cycle_id': 'c2', 'votes': {'a1': {'action': 'PUT'}}}
    with open(tmp_path / 'votes-2026-01-01.jsonl', 'a',
              encoding='utf-8') as fh:
        fh.write(json.dumps(votos2) + '\n')
    assert 'c2' in _export_votos(tmp_path)
    _escreve(tmp_path, 'cycle-log.jsonl',
             [json.dumps({'symbol': 'frxEURUSD'})])
    assert len(_tail_linhas(tmp_path / 'cycle-log.jsonl')) == 1
    with open(tmp_path / 'cycle-log.jsonl', 'a', encoding='utf-8') as fh:
        fh.write(json.dumps({'symbol': 'frxGBPUSD'}) + '\n')
    assert len(_tail_linhas(tmp_path / 'cycle-log.jsonl')) == 2


def test_cache_nao_confunde_rewrite_com_append(tmp_path):
    linha = {'symbol': 'frxEURUSD', 'ts_epoch': 1700000000,
             'approved': False, 'gate_reason': 'sem_quorum',
             'quorum_dir': 3,
             'votes': {'a1': {'action': 'CALL', 'confidence': 0.6}}}
    _escreve(tmp_path, 'cycle-log.jsonl', [json.dumps(linha)])
    assert montar_status(tmp_path)['agentes_quorum_dir'] == 3
    # Rewrite maior no mesmo arquivo nao e append: relitura completa.
    linha2 = dict(linha, quorum_dir=5, pad='w' * 500)
    _escreve(tmp_path, 'cycle-log.jsonl', [json.dumps(linha2)])
    assert montar_status(tmp_path)['agentes_quorum_dir'] == 5
