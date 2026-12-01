"""Pacote 6, onda 1: modulos ligados atras de flag nunca abrem caminho REAL.

Prova estatica (AST, sem executar): o fecho transitivo de imports de cada
modulo da onda 1 dentro de engine/ nao alcanca execucao de ordem nem a
configuracao REAL. A lista cresce junto com cada ligacao (um commit por item).
"""
import ast
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

# Modulos da onda 1 (candidatos da fila D e B que se provam em Linux).
ONDA1 = [
    'engine/data/agent_selection_runtime.py',
    'engine/data/coverage_catalog.py',
    'engine/data/selection_decision_artifact.py',
    'engine/data/selection_receipt_store.py',
    'engine/data/analysis_receipt.py',
    'engine/data/selection_indicators.py',
    'engine/data/selection_decision_artifact.py',
    'engine/data/selection_receipt_store.py',
    'engine/data/selection_receipt_store.py',
    'engine/application/session_binding.py',
    'engine/relay/browser_fallback_guard.py',
    'engine/jobs/backup.py',
    'engine/agents/seletor_sombra.py',
    'engine/data/agent_selection_runtime.py',
    'engine/data/coverage_catalog.py',
    'engine/data/analysis_receipt.py',
    'engine/data/history_repository.py',
    'engine/ops/coleta_universo.py',
    'engine/data/selection_indicators.py',
]

# Alvos proibidos: execucao de ordem e config REAL.
PROIBIDOS = (
    'engine.execution.buy_port',
    'engine.execution.executor',
    'engine.execution.open_prepare',
    'engine.execution.buy_latch',
    'engine.execution.order_reconcile',
    'engine.ops.real_config',
)


def _mod_para_arquivo(mod):
    p = RAIZ / (mod.replace('.', '/') + '.py')
    if p.exists():
        return p
    p = RAIZ / mod.replace('.', '/') / '__init__.py'
    return p if p.exists() else None


def _imports(arq):
    arvore = ast.parse(arq.read_text(encoding='utf-8-sig'))
    achados = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            for a in no.names:
                achados.add(a.name)
        elif isinstance(no, ast.ImportFrom) and no.module and no.level == 0:
            achados.add(no.module)
            for a in no.names:
                achados.add(no.module + '.' + a.name)
    return {m for m in achados if m.startswith('engine')}


def _fecho(arq_inicial):
    visto, fila, mods = set(), [arq_inicial], set()
    while fila:
        arq = fila.pop()
        if arq in visto:
            continue
        visto.add(arq)
        for m in _imports(arq):
            mods.add(m)
            f = _mod_para_arquivo(m)
            if f is not None:
                fila.append(f)
    return mods


@pytest.mark.parametrize('rel', ONDA1)
def test_modulo_da_onda1_nao_alcanca_ordem_real(rel):
    arq = RAIZ / rel
    assert arq.exists(), rel
    alcanca = _fecho(arq)
    bad = sorted(m for m in alcanca
                 if any(m == p or m.startswith(p + '.') for p in PROIBIDOS))
    assert bad == [], f'{rel} alcanca caminho de ordem/REAL: {bad}'


def test_guarda_detecta_import_proibido(tmp_path):
    f = tmp_path / 'x.py'
    f.write_text('from engine.execution.buy_port import algo\n')
    assert any(m.startswith('engine.execution.buy_port')
               for m in _fecho(f))
