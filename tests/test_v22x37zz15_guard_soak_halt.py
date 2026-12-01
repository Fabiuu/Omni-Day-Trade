"""Guard 95% efetivo no continuo (decisão registrada): HALT_SISTEMA +
ENCERRAR_RUNNER graciosos, sem kill e sem relancar episodio depois do HALT.
O ps1 so e provado no Windows; aqui: forma do script e o lado Python."""
import json
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / 'scripts' / 'evidencia_harness'
       / 'ram_guard_amostrador.ps1').read_text(encoding='utf-8')


def test_ps1_soak_grava_halt_antes_do_encerrar_sem_kill():
    assert '[string]$SoakWorkRoot' in SRC
    i_halt = SRC.index("'\\HALT_SISTEMA'")
    i_enc = SRC.index("'\\ENCERRAR_RUNNER'")
    assert i_halt < i_enc
    for k in ('Stop-Process', 'taskkill', 'Remove-Item', '-Force -Id',
              'Kill('):
        assert k not in SRC
    assert 'Test-Path $halt' in SRC  # nunca sobrescreve HALT existente


def test_ps1_teste_controlado_nao_toca_a_ram_real():
    assert '[double]$UsedPercentSimulado = -1' in SRC
    assert '[switch]$UmaVez' in SRC
    assert re.search(r'if\(\$UsedPercentSimulado -ge 0\)', SRC)
    assert '[double]$GuardPct = $(if($env:ODT_RAM_GUARD_PCT){[double]$env:ODT_RAM_GUARD_PCT}else{95})' in SRC
    assert 'GuardPct deve ser maior que AvisoPct' in SRC


def test_ps1_dries_continuam_so_com_encerrar_nos_trials():
    # sem -SoakWorkRoot o comportamento antigo (trial*\work) fica igual
    assert "Get-ChildItem $OutDir -Directory -Filter 'trial*'" in SRC


def test_runner_trata_halt_sistema_como_parada():
    from scripts.aceite_1_live_demo import _parada_solicitada
    with tempfile.TemporaryDirectory() as d:
        w = Path(d)
        assert _parada_solicitada(w) is None
        (w / 'HALT_SISTEMA').write_text(json.dumps({'motivo': 'ram'}))
        assert _parada_solicitada(w) == 'HALT_SISTEMA'


def _helpers():
    import importlib.util
    f = ROOT / 'tests' / 'test_launcher_demo_continuo.py'
    spec = importlib.util.spec_from_file_location('tlc_helpers', f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_halt_ja_presente_nenhum_spawn(tmp_path):
    h = _helpers()
    cfg = h._cfg(tmp_path)
    work = tmp_path / 'work'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'HALT_SISTEMA').write_text('{"motivo":"ram_ge95_guard"}')
    rel = h.Relogio(1_000_000.0)
    spawn = h.SpawnFalso(rel)
    d, det = h._loop(cfg, rel, spawn)
    assert d == 'stop' and spawn.chamadas == []


def test_halt_durante_episodio_rc4_nao_sobe_outro(tmp_path):
    h = _helpers()
    cfg = h._cfg(tmp_path)
    work = tmp_path / 'work'
    rel = h.Relogio(1_000_000.0)
    base = h.SpawnFalso(rel, rcs=[4, 0, 0])

    def spawn(c, borda):
        (work / 'HALT_SISTEMA').write_text('{"motivo":"ram_ge95_guard"}')
        return base(c, borda)
    d, det = h._loop(cfg, rel, spawn)
    assert (d, det) == ('stop', 'halt_sistema')
    assert len(base.chamadas) == 1


def test_encerrar_runner_rc0_shutdown_endpoint_vira_halt_sem_relancar(tmp_path):
    h = _helpers()
    cfg = h._cfg(tmp_path)
    rel = h.Relogio(1_000_000.0)
    spawn = h.SpawnFalso(rel, rcs=[0, 0, 0])
    d, det = h._loop(cfg, rel, spawn,
                     status_final=lambda _c, run_id=None: 'shutdown_endpoint')
    assert d == 'halt'
    assert len(spawn.chamadas) == 1
    assert (tmp_path / 'work' / 'HALT_SISTEMA').exists()
