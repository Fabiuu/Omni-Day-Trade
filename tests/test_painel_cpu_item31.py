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
