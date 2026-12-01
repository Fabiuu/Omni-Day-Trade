import json
import threading

from engine.ops import jsonl_seguro as js


def test_append_concorrente_nao_mistura_linhas(tmp_path):
    arq = tmp_path / 'x.jsonl'

    def escreve(n):
        for i in range(60):
            js.append_linha(arq, {'t': n, 'i': i, 'epoch': 1795997440.123456,
                                  'pad': 'x' * 3000})

    ths = [threading.Thread(target=escreve, args=(n,)) for n in range(6)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    linhas = arq.read_text(encoding='utf-8').splitlines()
    assert len(linhas) == 360
    assert all(json.loads(x)['pad'] == 'x' * 3000 for x in linhas)


def test_leitor_ignora_ultima_incompleta_e_conta(tmp_path):
    arq = tmp_path / 'y.jsonl'
    arq.write_bytes(b'{"a": 1}\n{"b": 2}\n{"epoch": 179599')
    antes = js.stats()['ultima_incompleta']
    assert js.le_registros(arq) == [{'a': 1}, {'b': 2}]
    assert js.stats()['ultima_incompleta'] == antes + 1


def test_leitor_pula_quebrada_no_meio_mas_conta(tmp_path):
    arq = tmp_path / 'z.jsonl'
    arq.write_bytes(b'{"a": 1}\n  7440.5}\n{"c": 3}\n')
    antes = js.stats()['quebradas_no_meio']
    assert js.le_registros(arq) == [{'a': 1}, {'c': 3}]
    assert js.stats()['quebradas_no_meio'] == antes + 1


def test_ultima_valida_sem_lf_final_tambem_e_ignorada(tmp_path):
    arq = tmp_path / 'w.jsonl'
    arq.write_bytes(b'{"a": 1}\n{"b": 2}')
    assert js.le_registros(arq) == [{'a': 1}]


def test_arquivo_ausente_e_lista_vazia(tmp_path):
    assert js.le_registros(tmp_path / 'nao.jsonl') == []


def test_registra_do_launcher_usa_escrita_atomica(tmp_path):
    from types import SimpleNamespace
    from scripts.launcher_demo_continuo import _registra
    _registra(SimpleNamespace(work_root=str(tmp_path)), {'evento': 'x', 'n': 1})
    assert json.loads((tmp_path / 'launcher-continuo.jsonl').read_text()) == {'evento': 'x', 'n': 1}
