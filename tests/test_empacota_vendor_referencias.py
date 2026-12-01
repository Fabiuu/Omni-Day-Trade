"""Pacote do runner leva so as referencias do vendor que o agente cita."""
import subprocess
import tarfile
from pathlib import Path

import pytest

from engine.agents.knowledge import ROLE_KNOWLEDGE
import scripts.empacota_runner as emp

RAIZ = Path(__file__).resolve().parents[1]


def _sha_head():
    try:
        return subprocess.run(['git', '-C', str(RAIZ), 'rev-parse', 'HEAD'],
                              capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        pytest.skip('sem git')


def test_pacote_inclui_so_as_23_referencias_do_vendor(tmp_path):
    sha = _sha_head()
    refs = {s for r in ROLE_KNOWLEDGE.values() for s in r.sources}
    assert len(refs) == 23
    out = tmp_path / 'p.tar.gz'
    n, _dig = emp.empacota(RAIZ, sha, out)   # checker do launcher roda dentro
    with tarfile.open(out) as tf:
        nomes = {m.name.split('/', 1)[1] for m in tf.getmembers()
                 if m.isfile() and '/' in m.name}
    vendor = {x for x in nomes if x.startswith('vendor/')}
    assert vendor == refs
    assert 'MANIFEST.sha256' in nomes and n >= 23
