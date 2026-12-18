"""issue 65: prova de que i18n.test roda no CI (sem enfraquecer).

Cadeia completa: workflow web-tests dispara em web/** (dicionario,
UI e teste vivem em web/), compila lib/i18n.ts para o caminho que o
teste importa e roda node --test sobre tests/*.test.mjs, glob que
inclui i18n.test.mjs. Se qualquer elo sumir, esta guarda falha.
"""
import fnmatch
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def test_workflow_web_tests_dispara_e_roda_script():
    wf = (RAIZ / '.github' / 'workflows' / 'web-tests.yml').read_text(
        encoding='utf-8')
    assert wf.count("'web/**'") >= 2  # push e pull_request
    assert 'bash scripts/run_web_tests.sh' in wf
    assert 'working-directory: web' in wf


def test_script_compila_i18n_e_glob_inclui_o_teste():
    script = (RAIZ / 'web' / 'scripts' / 'run_web_tests.sh').read_text(
        encoding='utf-8')
    assert 'lib/i18n.ts --outDir /tmp/i18n-build' in script
    assert 'node --test tests/*.test.mjs' in script
    assert fnmatch.fnmatch('i18n.test.mjs', '*.test.mjs')
    # Compila ANTES de rodar os testes (o teste importa o build).
    assert (script.index('lib/i18n.ts')
            < script.index('node --test'))


def test_teste_i18n_importa_build_e_cobre_tres_idiomas():
    teste = (RAIZ / 'web' / 'tests' / 'i18n.test.mjs').read_text(
        encoding='utf-8')
    assert "/tmp/i18n-build/i18n.js" in teste
    assert 'cobertura: todo texto visivel' in teste
    assert 'paridade de chaves EN/ES' in teste
    assert (RAIZ / 'web' / 'lib' / 'i18n.ts').is_file()
