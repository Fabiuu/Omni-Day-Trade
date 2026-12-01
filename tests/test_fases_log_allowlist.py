"""Os campos novos de log precisam estar no allowlist do log_cycle (antes eram
descartados em silencio) e o t_ciclo_s so entra com ODT_FASES_LOG=1."""
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / 'scripts'
       / 'aceite_1_live_demo.py').read_text(encoding='utf-8')


def _allow_ast():
    import ast
    tree = ast.parse(SRC)
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == 'log_cycle':
            for c in ast.walk(n):
                if isinstance(c, ast.Tuple) and len(c.elts) > 50:
                    return {e.value for e in c.elts
                            if isinstance(e, ast.Constant)}
    raise AssertionError('allowlist nao encontrado')


def _allowlist():
    return {"'%s'" % k for k in _allow_ast()}


def test_campos_novos_no_allowlist():
    a = _allowlist()
    for k in ('entry_s', 'restam_s', 'desde_janela_s', 'reentradas',
              'bordas_encerradas_teto', 'fases', 'abertura', 'fecha_alvo',
              'api_confirmou', 'local', 'comparacao', 'local_pronto_lag_s',
              'api_lag_s'):
        assert "'%s'" % k in a


def test_t_ciclo_so_com_flag_e_sem_except_pass():
    i = SRC.index("os.environ.get('ODT_FASES_LOG') == '1'")
    bloco = SRC[i:i + 600]
    assert "safe['t_ciclo_s']" in bloco and "safe['restam_borda_s']" in bloco
    assert '_FASES_LOG_FALHAS' in bloco and 'pass' not in bloco.split(
        'safe.update')[0]
