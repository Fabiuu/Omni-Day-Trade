"""Pacote 6: ODT_NEWS_BOOT_DIAG. OFF = nenhum import nem leitura (igual ao
e2843b59); ON = so leitura, linha com caminhos e linhas por fonte."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def _env_min(tmp_path):
    """Env minimo portavel: POSIX (PATH+HOME) ou Windows (SystemRoot, PATH, perfil temp)."""
    import os
    if os.name == 'nt':
        env = {k: os.environ[k] for k in ('SystemRoot', 'SYSTEMROOT', 'PATH', 'PATHEXT', 'COMSPEC') if k in os.environ}
        env.update(USERPROFILE=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path), HOME=str(tmp_path))
        return env
    return {'PATH': '/usr/bin:/bin', 'HOME': str(tmp_path)}

ROOT = Path(__file__).resolve().parents[1]


def _db(path, linhas):
    c = sqlite3.connect(str(path))
    c.execute('CREATE TABLE source_items(source TEXT,link TEXT,title TEXT,'
              'published_epoch INTEGER,fetched_at INTEGER,attribution TEXT,'
              'PRIMARY KEY(source,link))')
    c.executemany('INSERT INTO source_items VALUES(?,?,?,?,?,?)', linhas)
    c.commit()
    c.close()


def test_diagnostico_conta_por_fonte_e_nao_altera_o_banco(tmp_path):
    from engine.ops import news_boot_diag as d
    db = tmp_path / 'n.sqlite'
    _db(db, [('ecb', 'a', 't', 1, 100, ''), ('ecb', 'b', 't', 1, 150, ''),
             ('federal_reserve', 'c', 't', 1, 120, '')])
    antes = db.read_bytes()
    out = d.diagnostico({'ODT_FOREX_NEWS_DB': str(db),
                         'ODT_FOREX_NEWS_STATUS': str(tmp_path / 'x.json')})
    assert out['ODT_FOREX_NEWS_DB']['exists'] is True
    assert out['ODT_FOREX_NEWS_STATUS']['exists'] is False
    assert out['ODT_FXNEWSBIAS_JSON']['path'] is None
    assert out['sources'] == {
        'ecb': {'rows': 2, 'max_fetched_at': 150},
        'federal_reserve': {'rows': 1, 'max_fetched_at': 120}}
    assert db.read_bytes() == antes
    assert sorted(p.name for p in tmp_path.iterdir()) == ['n.sqlite']
    json.dumps(out, allow_nan=False)


def test_diagnostico_erro_vira_classe_e_contador(tmp_path):
    from engine.ops import news_boot_diag as d
    ruim = tmp_path / 'vazio.sqlite'
    ruim.write_bytes(b'nao e sqlite')
    antes = d.FALHAS
    out = d.diagnostico({'ODT_FOREX_NEWS_DB': str(ruim)})
    assert out['sources'] == {'error': 'DatabaseError'}
    assert d.FALHAS == antes + 1 and out['falhas'] == antes + 1
    sem = d.diagnostico({'ODT_FOREX_NEWS_DB': str(tmp_path / 'nao.sqlite')})
    assert 'sources' not in sem
    assert not (tmp_path / 'nao.sqlite').exists()


def test_flag_literal_no_runner_e_off_por_padrao():
    from engine.ops import news_boot_diag as d
    src = (ROOT / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert "os.environ.get('%s') == '1'" % d.FLAG in src


def test_off_nao_importa_o_modulo_nem_le_disco(tmp_path):
    prog = (
        "import os,sys\n"
        "sys.path.insert(0,%r)\n"
        "os.environ['ODT_FOREX_NEWS_DB']=%r\n"
        "import scripts.aceite_1_live_demo as A\n"
        "print('engine.ops.news_boot_diag' in sys.modules)\n"
        % (str(ROOT), str(tmp_path / 'n.sqlite')))
    env = _env_min(tmp_path)
    r = subprocess.run([sys.executable, '-B', '-c', prog], env=env,
                       capture_output=True, text=True, cwd=str(tmp_path))
    assert r.returncode == 0, (r.stderr or '')[-300:]
    assert r.stdout.strip().splitlines()[-1] == 'False'
    assert os.listdir(tmp_path) == []


def test_diag_traz_pid_e_commit_lidos_de_git(tmp_path):
    from engine.ops import news_boot_diag as d
    g = tmp_path / '.git'
    (g / 'refs' / 'heads').mkdir(parents=True)
    (g / 'HEAD').write_text('ref: refs/heads/x\n')
    (g / 'refs' / 'heads' / 'x').write_text('a' * 40 + '\n')
    out = d.diagnostico({}, raiz=tmp_path)
    assert out['pid'] == os.getpid() and out['commit'] == 'a' * 40
    (g / 'refs' / 'heads' / 'x').unlink()
    (g / 'packed-refs').write_text('b' * 40 + ' refs/heads/x\n')
    assert d.diagnostico({}, raiz=tmp_path)['commit'] == 'b' * 40
    assert d.diagnostico({}, raiz=tmp_path / 'nada')['commit'] is None


def _worktree_detached(tmp_path):
    main = tmp_path / 'main'
    main.mkdir()
    subprocess.run(['git', 'init', '-q', '--template='], cwd=main, check=True,
                   capture_output=True, timeout=10)
    subprocess.run(['git', '-c', 'user.email=odt@example.invalid',
                    '-c', 'user.name=ODT tests', '-c', 'commit.gpgsign=false',
                    'commit', '-q', '--allow-empty', '-m', 'fixture'], cwd=main,
                   check=True, capture_output=True, timeout=10)
    expected = subprocess.run(['git', 'rev-parse', '--verify', 'HEAD'], cwd=main,
                              capture_output=True, text=True, check=True,
                              timeout=10).stdout.strip()
    wt = tmp_path / 'wt'
    subprocess.run(['git', 'worktree', 'add', '-q', '--detach', '--', str(wt)],
                   cwd=main, check=True, capture_output=True, timeout=10)
    assert (wt / '.git').is_file()
    return wt, expected


def test_diag_commit_worktree_detach(tmp_path):
    from engine.ops import news_boot_diag as d
    wt, expected = _worktree_detached(tmp_path)
    antes = d.FALHAS
    out = d.diagnostico({}, raiz=wt)
    assert out['commit'] == expected
    assert out['falhas'] == d.FALHAS == antes


def test_diag_commit_worktree_gitdir_relativo(tmp_path):
    from engine.ops import news_boot_diag as d
    wt, expected = _worktree_detached(tmp_path)
    git = wt / '.git'
    prefixo, _, alvo = git.read_text(encoding='ascii').strip().partition(':')
    assert prefixo == 'gitdir'
    repo = tmp_path / 'repo'
    repo.mkdir()
    gitdir = (git.parent / alvo.strip()).resolve()
    relativo = Path(os.path.relpath(gitdir, repo))
    assert not relativo.is_absolute()
    (repo / '.git').write_text('gitdir: ' + relativo.as_posix() + '\n',
                               encoding='ascii', newline='\n')
    antes = d.FALHAS
    out = d.diagnostico({}, raiz=repo)
    assert out['commit'] == expected
    assert out['falhas'] == d.FALHAS == antes


def test_diag_commit_checkout_invalido_contador(tmp_path):
    from engine.ops import news_boot_diag as d
    repo = tmp_path / 'repo'
    repo.mkdir()
    (repo / '.git').write_text('gitdir: ../ausente\n', encoding='ascii',
                               newline='\n')
    antes = d.FALHAS
    out = d.diagnostico({}, raiz=repo)
    assert out['commit'] is None
    assert out['falhas'] == d.FALHAS == antes + 1


def test_diag_rejeita_ref_e_oid_invalidos(tmp_path):
    from engine.ops import news_boot_diag as d
    git = tmp_path / '.git'
    refs = git / 'refs' / 'heads'
    refs.mkdir(parents=True)
    head = git / 'HEAD'
    (tmp_path / 'fora').write_text('a' * 40, encoding='ascii')
    (refs / 'main').write_text('b' * 40 + 'texto', encoding='ascii')
    (git / 'packed-refs').write_text('x' * 40 + ' refs/heads/packed\n', encoding='ascii')
    for invalid in ('ref: refs/heads/../../../fora', 'ref: refs/heads/.oculto',
                    'ref: refs/heads/main.lock', 'ref: refs/heads/main',
                    'ref: refs/heads/packed', 'a' * 40 + 'texto', 'x' * 40):
        head.write_text(invalid + '\n', encoding='ascii')
        antes = d.FALHAS
        out = d.diagnostico({}, raiz=tmp_path)
        assert out['commit'] is None
        assert out['falhas'] == d.FALHAS == antes + 1
    head.write_text('c' * 40 + '\n', encoding='ascii')
    antes = d.FALHAS
    out = d.diagnostico({}, raiz=tmp_path)
    assert out['commit'] == 'c' * 40
    assert out['falhas'] == d.FALHAS == antes
