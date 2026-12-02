"""O pre-pr tem de rodar TODO teste de docs/inventario (o #103 passou com o
test_revisao_cobre_todos_do_inventario vermelho porque o pre-pr era manual e
parcial). Se aparecer teste novo de inventario/revisao/flags/modulos, entra aqui."""
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]
PADRAO = re.compile(r'^test_(inventario_modulos|revisao_modulos_cobre_inventario|flags_opt_in_tabela|modulos_legado_parados|.*checa_modulos)\.py$')


def test_pre_pr_lista_todos_os_testes_de_docs_inventario():
    script = (RAIZ / 'scripts' / 'pre_pr.sh').read_text(encoding='utf-8')
    achados = sorted(p.name for p in (RAIZ / 'tests').glob('test_*.py') if PADRAO.match(p.name))
    assert achados, 'padrao nao achou nenhum teste de docs'
    faltando = [n for n in achados if f'tests/{n}' not in script]
    assert not faltando, f'pre_pr.sh nao roda: {faltando}'
    assert 'test_revisao_modulos_cobre_inventario.py' in script
    assert 'tests/test_guardas_lista_completa.py' in script
