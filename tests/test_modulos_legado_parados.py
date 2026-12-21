"""decisão registrada: os legados ficam parados, marcados no inventario, sem apagar
nem mover. A lista versionada e o inventario precisam concordar.

Frente 3: forex_demo_state saiu da lista (25, nao 26) porque e vivo via
painel; nao e legado parado."""
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _lista():
    return [x.strip() for x in (RAIZ / 'docs' / 'MODULOS_LEGADO.txt'
                                ).read_text(encoding='utf-8').splitlines()
            if x.startswith('engine/')]


def test_legados_existem_e_estao_marcados_no_inventario():
    lista = _lista()
    assert len(lista) == 25 and len(set(lista)) == 25
    inv = (RAIZ / 'docs' / 'INVENTARIO_MODULOS.md').read_text(
        encoding='utf-8')
    for rel in lista:
        assert (RAIZ / rel).is_file(), rel
        linha = [x for x in inv.splitlines() if x.startswith('| %s |' % rel)]
        assert linha and 'LEGADO (parado' in linha[0], rel


def test_so_os_legados_listados_levam_a_marca():
    inv = (RAIZ / 'docs' / 'INVENTARIO_MODULOS.md').read_text(
        encoding='utf-8')
    marcados = {x.split('|')[1].strip() for x in inv.splitlines()
                if x.startswith('| engine/') and 'LEGADO (parado' in x}
    assert marcados == set(_lista())
