"""Os 7 diagnosticos liberados no allowlist (+ erro) chegam ao cycle-log, o
feed_diag e sanitizado e o leitor do painel segue lendo a linha."""
import json
from pathlib import Path

import scripts.aceite_1_live_demo as m
from engine.storage.continuo_status import read_continuo_ciclos

SRC = Path(m.__file__).read_text(encoding='utf-8')


def _allow_ast():
    import ast
    for n in ast.walk(ast.parse(SRC)):
        if isinstance(n, ast.FunctionDef) and n.name == 'log_cycle':
            for c in ast.walk(n):
                if isinstance(c, ast.Tuple) and len(c.elts) > 50:
                    return {e.value for e in c.elts
                            if isinstance(e, ast.Constant)}
    raise AssertionError('allowlist nao encontrado')


def test_allowlist_tem_os_diagnosticos_e_contract_id_memorias_ficam_fora():
    a = _allow_ast()
    for k in ('decisao_epoch', 'borda_epoch', 'tolerancia_s', 'warning',
              'missing_pairs', 'sondas_borda', 'feed_diag', 'erro'):
        assert k in a
    assert 'contract_id' not in a and 'memorias' not in a


def test_diag_sano_descarta_segredo_e_aninhado():
    d = {'exception': 'OSError', 'errno': 10054, 'site': 'a/b.py:12',
         'url': 'https://x.test/?k=abc', 'corpo': 'Bearer abc def',
         'aninhado': {'a': 1}, 'ok': True, 'bad key': 1, 'n': float('nan')}
    out = m._diag_sano(d)
    assert out == {'exception': 'OSError', 'errno': 10054, 'ok': True}
    assert m._diag_sano('x') is None


def test_painel_le_linha_com_campos_novos(tmp_path):
    linha = dict(approved=False, gate_reason='borda_encerrada_e8',
                 ts_epoch=1796013000, restam_s=1.2, reentradas=3,
                 bordas_encerradas_teto=1, fases={'sonda_s': 0.3},
                 warning='risk_scope_partial_pairs', missing_pairs=['frxX'],
                 feed_diag={'exception': 'OSError'}, erro='ValueError',
                 timing_only=True, decisao_epoch=1796012990,
                 borda_epoch=1796013000, tolerancia_s=8, sondas_borda=2)
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps(linha) + '\n', encoding='utf-8')
    out = read_continuo_ciclos(tmp_path, limit=10)
    assert out['source'] == 'cycle_log' and len(out['ciclos']) == 1
