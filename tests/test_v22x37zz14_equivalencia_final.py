"""v22x37zz14 (revisto no commit do fallback_sem_voto): a equivalencia
versionada 9001aedc so valia com launcher e testes alterados. O runner
mudou (fallback sem voto nao compra), entao NAO existe equivalencia: o
arquivo ops/equivalencia-evidencia.json fica ausente e o gate de evidencia
exige dry oficial neste commit."""
from pathlib import Path
from types import SimpleNamespace

from scripts.launcher_demo_continuo import _commit_equivalente

ROOT = Path(__file__).resolve().parent.parent


def test_sem_arquivo_de_equivalencia_apos_mudanca_de_runner():
    assert not (ROOT / 'ops' / 'equivalencia-evidencia.json').exists()
    cfg = SimpleNamespace(runner_root=str(ROOT))
    assert _commit_equivalente(cfg) is None
