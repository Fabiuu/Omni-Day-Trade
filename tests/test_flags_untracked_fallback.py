"""v22x38d (decisão registrada): _rastreados cobre arquivos NAO commitados
(--others --exclude-standard). Sem o fallback, um script novo so entrava
na tabela de flags DEPOIS do commit e a guarda da tabela falhava falso
no intervalo (falha de 19:35 no Codespace)."""
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
import importlib
inv = importlib.import_module('inventario_flags')


def _git(root, *args):
    subprocess.run(['git'] + list(args), cwd=root, check=True,
                   capture_output=True, env={'PATH': '/usr/bin:/bin',
                                             'HOME': str(root)})


def test_rastreados_inclui_nao_commitados(tmp_path):
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts' / 'ja_commitado.py').write_text(
        "X='ODT_FLAG_AAA'\n", encoding='utf-8')
    _git(tmp_path, 'init', '-q')
    _git(tmp_path, 'add', '.')
    _git(tmp_path, '-c', 'user.email=t@t', '-c', 'user.name=t',
         'commit', '-qm', 'init')
    (tmp_path / 'scripts' / 'novo_nao_commitado.py').write_text(
        "Y='ODT_FLAG_BBB'\n", encoding='utf-8')
    achados = inv._rastreados(tmp_path, ('scripts',))
    assert 'scripts/ja_commitado.py' in achados
    assert 'scripts/novo_nao_commitado.py' in achados
    assert achados == sorted(set(achados))


def test_tabela_estavel_antes_e_depois_do_commit(tmp_path):
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts' / 'launcher_demo_continuo.py').write_text(
        "_PERFIL_ENV_FIXA = {}\n", encoding='utf-8')
    (tmp_path / 'docs').mkdir()
    _git(tmp_path, 'init', '-q')
    _git(tmp_path, 'add', '.')
    _git(tmp_path, '-c', 'user.email=t@t', '-c', 'user.name=t',
         'commit', '-qm', 'init')
    (tmp_path / 'scripts' / 'novo.py').write_text(
        "Z = 'ODT_FLAG_CCC'\n", encoding='utf-8')
    antes = inv.gera(tmp_path)
    _git(tmp_path, 'add', '.')
    _git(tmp_path, '-c', 'user.email=t@t', '-c', 'user.name=t',
         'commit', '-qm', 'add novo')
    depois = inv.gera(tmp_path)
    assert antes == depois
    assert 'ODT_FLAG_CCC' in antes
