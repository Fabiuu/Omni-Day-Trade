from tests.helpers.arquivos_rastreados import rastreados


def test_sem_git_varre_a_arvore_e_ignora_caches(tmp_path):
    (tmp_path / 'engine').mkdir()
    (tmp_path / 'engine' / 'a.py').write_text('x')
    (tmp_path / 'engine' / '__pycache__').mkdir()
    (tmp_path / 'engine' / '__pycache__' / 'a.pyc').write_text('x')
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts' / 'b.py').write_text('x')
    assert rastreados(tmp_path, 'engine', 'scripts') == ['engine/a.py', 'scripts/b.py']
    assert rastreados(tmp_path) == ['engine/a.py', 'scripts/b.py']
