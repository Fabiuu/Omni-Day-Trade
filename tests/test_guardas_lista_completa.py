"""O alvo 'guardas' (tests/guardas.txt) lista so arquivos que existem e inclui todo
test_*guarda*, sem_cripto, senha_nunca_vaza, rastreados, bind, layout, grid."""
import re
from pathlib import Path

T = Path(__file__).resolve().parent
PADRAO = re.compile(r'guarda|sem_cripto|senha_nunca|rastreados|bind_|layout|grid_|checa_modulos')


def _lista():
    return [ln.strip() for ln in (T / 'guardas.txt').read_text(encoding='utf-8').splitlines()
            if ln.strip() and not ln.startswith('#')]


def test_todos_existem():
    assert [x for x in _lista() if not (T.parent / x).is_file()] == []


def test_toda_guarda_por_nome_esta_na_lista():
    lst = set(_lista())
    falta = sorted('tests/' + p.name for p in T.glob('test_*.py')
                   if PADRAO.search(p.name) and 'tests/' + p.name not in lst)
    assert falta == [], 'adicione a tests/guardas.txt: %s' % falta


def test_guardas_obrigatorias():
    lst = set(_lista())
    for x in ('test_v22x37zz33_sem_cripto', 'test_v22x37zz32_checa_modulos',
              'test_backup_senha_nunca_vaza', 'test_arquivos_rastreados_sem_git',
              'test_bind_somente_loopback', 'test_guarda_fallbacks_ast',
              'test_painel_layout_cartoes_laterais', 'test_painel_grid_filhos_com_area'):
        assert 'tests/%s.py' % x in lst, x
