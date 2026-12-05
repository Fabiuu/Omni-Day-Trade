"""Guarda: todo .github/workflows/*.yml precisa parsear com yaml.safe_load.
Sem PyYAML o teste FALHA ALTO (sem skip, sem importorskip)."""
import pathlib
RAIZ = pathlib.Path(__file__).resolve().parents[1]

def _verificar(pasta):
    import yaml  # ImportError = falha alta, de proposito
    arquivos = sorted(pasta.glob('*.yml'))
    assert arquivos, 'nenhum workflow .yml encontrado em ' + str(pasta)
    ruins = []
    for arq in arquivos:
        try:
            yaml.safe_load(arq.read_text(encoding='utf-8'))
        except yaml.YAMLError as exc:
            ruins.append(arq.name + ': ' + str(exc).splitlines()[0])
    return ruins

def test_workflows_yaml_parseiam():
    ruins = _verificar(RAIZ / '.github' / 'workflows')
    assert not ruins, 'workflow YAML invalido: ' + '; '.join(ruins)

def test_workflow_yaml_quebrado_e_detectado(tmp_path):
    (tmp_path / 'bom.yml').write_text('a: 1\n', encoding='utf-8')
    (tmp_path / 'ruim.yml').write_text('- name: x: y\n  run: [\n', encoding='utf-8')
    ruins = _verificar(tmp_path)
    assert len(ruins) == 1 and ruins[0].startswith('ruim.yml')
