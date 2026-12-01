"""Guarda: BLS/BCB/IBGE (macro_collector) ficam fora da decisao."""
import pathlib
import re

from engine.data.source_registry import get_source_by_id

RAIZ = pathlib.Path(__file__).resolve().parents[1]
PAD = re.compile(r'(^|\n)\s*(from|import)\s+[\w\.]*macro_collector\b')


def test_nenhum_modulo_de_producao_importa_macro_collector():
    ofensores = []
    for pasta in ('engine', 'scripts'):
        for p in (RAIZ / pasta).rglob('*.py'):
            if p.name == 'macro_collector.py':
                continue
            if PAD.search(p.read_text(encoding='utf-8', errors='replace')):
                ofensores.append(p.relative_to(RAIZ).as_posix())
    assert ofensores == []


def test_bls_v1_desligada_por_padrao():
    s = get_source_by_id('bls_v1')
    assert s is not None
    assert s.enabled_default is False
