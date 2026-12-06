"""Prova do sharding pos-T7: descarta do manifesto e glob *_test.py.

O teste executa o python REAL do step 'resolve shard file list' de
.github/workflows/suite-completa.yml (extraido do YAML, nao copiado) num
sandbox temporario, com manifesto e arquivos fabricados:

1) arquivo listado no manifesto que nao existe mais no disco e descartado
   com UMA linha de log e NAO derruba a resolucao (exit 0);
2) o glob inclui *_test.py (alem de test_*.py): arquivo *_test.py fora do
   manifesto e auto-atribuido a um shard, e arquivo *_test.py ja listado
   no manifesto e mantido uma unica vez (os dois globs se sobrepoem em
   test_*_test.py, sem duplicar).
"""
import json
import subprocess
import sys
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[1]
WORKFLOW = RAIZ / '.github' / 'workflows' / 'suite-completa.yml'


def _snippet_resolve(shard):
    """Extrai o python do step 'resolve shard file list' do workflow real."""
    doc = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))
    steps = doc['jobs']['shard']['steps']
    step = next(s for s in steps if s.get('name') == 'resolve shard file list')
    linhas = step['run'].splitlines()
    assert linhas[0].strip() == "python - <<'PY'"
    fim = linhas.index('PY', 1)
    codigo = '\n'.join(linhas[1:fim])
    return codigo.replace('${{ matrix.shard }}', str(shard))


def _sandbox(tmp_path, manifesto, existentes):
    (tmp_path / '.github').mkdir()
    (tmp_path / '.github' / 'shards.json').write_text(
        json.dumps(manifesto), encoding='utf-8')
    (tmp_path / 'tests').mkdir()
    for nome in existentes:
        (tmp_path / nome).write_text(
            'def test_x():\n    assert True\n', encoding='utf-8')
    return tmp_path


def _roda(tmp_path, shard):
    return subprocess.run(
        [sys.executable, '-c', _snippet_resolve(shard)],
        cwd=tmp_path, capture_output=True, text=True, timeout=60,
    )


def _shard_txt(tmp_path, shard):
    return (tmp_path / ('shard-%d.txt' % shard)).read_text(
        encoding='utf-8').splitlines()


def test_manifesto_removido_descartado_e_glob_inclui_underscore_test(tmp_path):
    manifesto = {
        'shard1': ['tests/test_a.py', 'tests/test_removido.py'],
        'shard2': ['tests/test_b.py', 'tests/test_c.py'],
        'shard3': ['tests/test_d.py', 'tests/test_e.py'],
        'shard4': ['tests/test_f.py', 'tests/test_g.py'],
    }
    # tests/test_removido.py esta no manifesto mas NAO existe no disco;
    # tests/extra_test.py existe, fora do manifesto, so casa *_test.py.
    existentes = ['tests/test_%s.py' % c for c in 'abcdefg']
    existentes.append('tests/extra_test.py')
    _sandbox(tmp_path, manifesto, existentes)

    proc = _roda(tmp_path, 1)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    descartadas = [l for l in proc.stdout.splitlines() if 'descartado' in l]
    assert len(descartadas) == 1
    assert 'tests/test_removido.py' in descartadas[0]
    assert 'ERRO' not in proc.stdout
    shard1 = _shard_txt(tmp_path, 1)
    assert 'tests/test_a.py' in shard1
    assert 'tests/extra_test.py' in shard1
    assert 'tests/test_removido.py' not in shard1

    # os demais shards nao sao afetados pelo descarte
    proc2 = _roda(tmp_path, 2)
    assert proc2.returncode == 0, proc2.stdout + proc2.stderr
    assert _shard_txt(tmp_path, 2) == ['tests/test_b.py', 'tests/test_c.py']


def test_arquivo_underscore_test_no_manifesto_mantido_uma_vez(tmp_path):
    manifesto = {
        'shard1': ['tests/test_a.py', 'tests/test_duplo_test.py'],
        'shard2': ['tests/test_b.py', 'tests/na_lista_test.py'],
        'shard3': ['tests/test_d.py'],
        'shard4': ['tests/test_f.py'],
    }
    existentes = ['tests/test_a.py', 'tests/test_duplo_test.py',
                  'tests/test_b.py', 'tests/na_lista_test.py',
                  'tests/test_d.py', 'tests/test_f.py']
    _sandbox(tmp_path, manifesto, existentes)

    proc = _roda(tmp_path, 1)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert 'descartado' not in proc.stdout
    # test_duplo_test.py casa os dois globs e nao pode duplicar
    shard1 = _shard_txt(tmp_path, 1)
    assert shard1.count('tests/test_duplo_test.py') == 1

    proc2 = _roda(tmp_path, 2)
    assert proc2.returncode == 0, proc2.stdout + proc2.stderr
    shard2 = _shard_txt(tmp_path, 2)
    assert shard2.count('tests/na_lista_test.py') == 1
    assert 'auto-assigned (novo): tests/na_lista_test.py' not in proc2.stdout
