"""Guarda (ordem 03/12): ODT_GOLDEN_REPLAY so pode ser SETADA por
fixtures de replay (tests/, via monkeypatch). Launcher, instalador,
engine e perfis NUNCA tocam nela; o runner so LE (os.environ.get).
Se algum dia vazar para o vivo, o relatorio de domingo some calado -
exatamente o cenario que a ordem proibe."""
import re
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
FLAG = 'ODT_GOLDEN_REPLAY'
# alem de tests/, so estes arquivos conhecem a literal da flag:
PERMITIDOS = frozenset({
    'scripts/aceite_1_live_demo.py',  # leitura unica (os.environ.get)
    'docs/FLAGS_OPT_IN.md',           # tabela gerada
    'docs/FLAGS_OPT_IN_NOTAS.txt',    # nota da decisao
})


def _arquivos_com_flag():
    rels = subprocess.run(['git', 'ls-files'], cwd=RAIZ, check=True,
                          capture_output=True, text=True).stdout.split()
    hits = []
    for rel in rels:
        try:
            if FLAG in (RAIZ / rel).read_text(encoding='utf-8',
                                              errors='replace'):
                hits.append(rel)
        except OSError:
            continue
    return hits


def test_flag_so_aparece_em_tests_e_permitidos():
    for rel in _arquivos_com_flag():
        assert rel.startswith('tests/') or rel in PERMITIDOS, (
            'flag de replay fora de tests/: %s' % rel)


def test_runner_so_le_nunca_seta():
    src = (RAIZ / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    proibido = re.compile(
        r"environ\s*\[[^]]*%s[^]]*\]\s*=[^=]|setenv|putenv|\$env:%s"
        % (FLAG, FLAG))
    for n, linha in enumerate(src.splitlines(), 1):
        if FLAG in linha:
            assert not proibido.search(linha), 'linha %d: %s' % (n, linha)
