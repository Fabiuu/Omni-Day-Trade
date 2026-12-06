"""Guarda: toda entrada de GUARDAS_ESTATICAS no pre_pr.sh existe; entrada
arquivo.py::teste exige def/async def com esse nome no topo do arquivo,
pra um rename nao tirar um pin da lista calado."""
import ast, pathlib, re
RAIZ = pathlib.Path(__file__).resolve().parents[1]

def _entradas_guardas_estaticas():
    script = (RAIZ / 'scripts' / 'pre_pr.sh').read_text(encoding='utf-8')
    bloco = re.search(r'GUARDAS_ESTATICAS=\(([^)]*)\)', script).group(1)
    return [ln.strip() for ln in bloco.splitlines() if ln.strip().startswith('tests/')]

def test_toda_entrada_das_guardas_estaticas_existe():
    ruins = []
    entradas = _entradas_guardas_estaticas()
    OBRIGATORIAS = (
        'tests/test_forex_host_context_roles.py',
        'tests/test_pin_opentelemetry_api.py',
        'tests/test_forex_demo_host.py::test_static_host_has_no_order_import_or_invocation',
        'tests/test_forex_public_catalog_receipt.py::test_no_essential_asserts_and_import_surface',
        'tests/test_panel_receiver_fixture.py::test_no_effect_imports',
        'tests/test_personal_app_readiness.py::test_no_effect_import_surface',
    )
    faltando = [e for e in OBRIGATORIAS if e not in entradas]
    assert entradas, 'GUARDAS_ESTATICAS vazia ou nao encontrada no pre_pr.sh'
    assert not faltando, 'entradas obrigatorias ausentes em GUARDAS_ESTATICAS: ' + ', '.join(faltando)
    for entrada in entradas:
        partes = entrada.split('::')
        if len(partes) > 3 or any('[' in p for p in partes):
            ruins.append(entrada + ' (formato nao suportado)')
            continue
        arquivo = partes[0]
        alvo = RAIZ / arquivo
        if not alvo.is_file():
            ruins.append(entrada + ' (arquivo inexistente)')
            continue
        if len(partes) == 2:
            teste = partes[1]
            arvore = ast.parse(alvo.read_text(encoding='utf-8'), filename=arquivo)
            nomes = {n.name for n in arvore.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            if teste not in nomes:
                ruins.append(entrada + ' (teste nao existe no arquivo)')
        elif len(partes) == 3:
            classe, metodo = partes[1], partes[2]
            arvore = ast.parse(alvo.read_text(encoding='utf-8'), filename=arquivo)
            nos_classe = [n for n in arvore.body if isinstance(n, ast.ClassDef) and n.name == classe]
            if not nos_classe or not any(
                isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == metodo
                for n in nos_classe[0].body
            ):
                ruins.append(entrada + ' (classe ou metodo inexistente no arquivo)')
    assert not ruins, 'entradas quebradas em GUARDAS_ESTATICAS: ' + ', '.join(ruins)
