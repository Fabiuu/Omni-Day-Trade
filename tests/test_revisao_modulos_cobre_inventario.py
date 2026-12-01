"""Todo modulo 'faltando ligacao' ou 'incompleto' do inventario tem decisao
na revisao (docs/REVISAO_MODULOS_FALTANDO_LIGACAO.md)."""
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _mods(arq, filtro):
    out = set()
    for ln in (RAIZ / 'docs' / arq).read_text(encoding='utf-8').splitlines():
        c = [x.strip() for x in ln.strip().strip('|').split('|')]
        if ln.startswith('| engine/') and filtro(c):
            out.add(c[0])
    return out


def test_revisao_cobre_todos_do_inventario():
    inv = _mods('INVENTARIO_MODULOS.md',
                lambda c: c[2] in ('faltando ligacao', 'incompleto'))
    rev = _mods('REVISAO_MODULOS_FALTANDO_LIGACAO.md', lambda c: True)
    assert inv and inv == rev
