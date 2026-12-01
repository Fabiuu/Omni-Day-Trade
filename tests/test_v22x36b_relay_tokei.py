"""v22x36b (decisão registrada item 6): relay publica a leitura do gate
Tokei do ciclo como campo proprio (nao voto), sanitizada; ausente ou
invalida = None (UI mostra 'aguardando leitura', nunca inventa)."""
import json

from engine.application.forex_demo_relay import _valida_tokei, montar_status


def _workroot(tmp_path, linhas):
    for nome, rows in linhas.items():
        (tmp_path / nome).write_text(
            ''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
    return tmp_path


def test_valida_tokei_campos_do_painel():
    out = _valida_tokei({'block_new_entries': True,
                         'reason_code': 'high_impact_news',
                         'enabled': True, 'rationale': 'x' * 500})
    assert out == {'block_new_entries': True,
                   'reason_code': 'high_impact_news', 'enabled': True}


def test_valida_tokei_invalido_e_none():
    assert _valida_tokei(None) is None
    assert _valida_tokei('BLOQUEADO') is None
    assert _valida_tokei({'block_new_entries': 'sim'}) is None
    assert _valida_tokei({'reason_code': 'clear'}) is None


def test_montar_status_publica_tokei_da_linha_dos_votos(tmp_path):
    root = _workroot(tmp_path, {
        'cycle-log.jsonl': [
            {'symbol': 'frxEURUSD',
             'votes': {'favor': {'action': 'CALL'}},
             'tokei': {'block_new_entries': False, 'reason_code': 'clear',
                       'enabled': True}},
        ],
    })
    st = montar_status(str(root))
    assert st['tokei'] == {'block_new_entries': False,
                           'reason_code': 'clear', 'enabled': True}


def test_montar_status_sem_tokei_e_none(tmp_path):
    root = _workroot(tmp_path, {
        'cycle-log.jsonl': [
            {'symbol': 'frxEURUSD', 'votes': {'favor': {'action': 'PUT'}}},
        ],
    })
    st = montar_status(str(root))
    assert st['tokei'] is None
