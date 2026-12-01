"""Trava de modulos (regra fixa o dono 27/11): mapa, alcance, duplicata."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    'checa_modulos', ROOT / 'scripts' / 'checa_modulos.py')
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)


def test_repo_passa_na_trava():
    erros, _avisos = cm.checa(ROOT)
    assert erros == [], erros[:10]


def _arvore(tmp, extra_mapa='', conhecidos=''):
    (tmp / 'engine').mkdir()
    (tmp / 'scripts').mkdir()
    (tmp / 'docs').mkdir()
    (tmp / 'engine' / 'a.py').write_text('"""A."""\nimport engine.b\n')
    (tmp / 'engine' / 'b.py').write_text('"""B."""\ndef f(x):\n    return x\n')
    (tmp / 'scripts' / 'aceite_1_live_demo.py').write_text('import engine.a\n')
    (tmp / 'docs' / 'MAPA_MODULOS.md').write_text(
        '- `engine/a.py`: A\n- `engine/b.py`: B\n' + extra_mapa)
    (tmp / 'docs' / 'MODULOS_SEM_IMPORT_CONHECIDOS.txt').write_text(conhecidos)


def test_arvore_ok(tmp_path):
    _arvore(tmp_path)
    assert cm.checa(tmp_path)[0] == []


def test_modulo_fora_do_mapa_falha(tmp_path):
    _arvore(tmp_path)
    (tmp_path / 'engine' / 'c.py').write_text('import engine.a\n')
    (tmp_path / 'scripts' / 'aceite_1_live_demo.py').write_text(
        'import engine.a\nimport engine.c\n')
    assert any('fora do mapa: engine/c.py' in e for e in cm.checa(tmp_path)[0])


def test_modulo_novo_sem_import_falha_e_conhecido_passa(tmp_path):
    _arvore(tmp_path, extra_mapa='- `engine/d.py`: D\n')
    (tmp_path / 'engine' / 'd.py').write_text('"""D."""\n')
    assert any('sem import alcancavel' in e for e in cm.checa(tmp_path)[0])
    (tmp_path / 'docs' / 'MODULOS_SEM_IMPORT_CONHECIDOS.txt').write_text(
        'engine/d.py\n')
    assert cm.checa(tmp_path)[0] == []


def test_mapa_com_arquivo_inexistente_falha(tmp_path):
    _arvore(tmp_path, extra_mapa='- `engine/zzz.py`: fantasma\n')
    assert any('mapa sem arquivo: engine/zzz.py' in e for e in cm.checa(tmp_path)[0])


def test_funcao_duplicada_avisa_sem_falhar(tmp_path):
    _arvore(tmp_path)
    (tmp_path / 'engine' / 'a.py').write_text(
        '"""A."""\nimport engine.b\ndef f(x):\n    return x\n')
    erros, avisos = cm.checa(tmp_path)
    assert erros == [] and any('funcao duplicada f/1' in a for a in avisos)
