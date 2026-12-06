"""v22x37zz3: semente opcional do cache do estudo base no work do trial."""
import json
import subprocess
import sys
import time
from pathlib import Path

from scripts import seed_base_study as sb

RAIZ = Path(__file__).resolve().parent.parent
HOJE = time.strftime('%Y-%m-%d', time.gmtime())
FIXA = '2026-01-15'


def _cache(d, par, data=HOJE):
    d.mkdir(parents=True, exist_ok=True)
    (d / ('%s.json' % par)).write_text(json.dumps(
        {'date': data, 'study': {'10|rsi_extreme': {'rate': .6}}}))


def test_copia_para_work_base_study(tmp_path):
    src, dst = tmp_path / 'src', tmp_path / 'work'
    _cache(src, 'frxEURUSD')
    _cache(src, 'frxGBPUSD')
    (src / 'lixo.json').write_text('{}')
    rc, out = sb.semeia(src, dst, HOJE, True)
    assert rc == 0 and out['copiados'] == 2
    assert sorted(p.name for p in (dst / 'base-study').iterdir()) == [
        'frxEURUSD.json', 'frxGBPUSD.json']


def test_aceita_pasta_com_subpasta_base_study(tmp_path):
    _cache(tmp_path / 'w' / 'base-study', 'frxEURUSD')
    rc, out = sb.semeia(tmp_path / 'w', tmp_path / 'dst', HOJE, True)
    assert rc == 0 and out['copiados'] == 1


def test_velho_com_exige_hoje_rc3_e_sem_exige_copia(tmp_path):
    src = tmp_path / 'src'
    _cache(src, 'frxEURUSD', '2020-01-01')
    _cache(src, 'frxGBPUSD')
    rc, out = sb.semeia(src, tmp_path / 'a', HOJE, True)
    assert rc == 3 and out['velhos'] == 1 and out['copiados'] == 1
    rc, out = sb.semeia(src, tmp_path / 'b', HOJE, False)
    assert rc == 0 and out['copiados'] == 2


def test_vazio_ausente_e_formato_invalido_rc2(tmp_path):
    assert sb.semeia(tmp_path / 'nao', tmp_path / 'd', HOJE)[0] == 2
    src = tmp_path / 'src'
    src.mkdir()
    (src / 'frxEURUSD.json').write_text('[1]')
    rc, out = sb.semeia(src, tmp_path / 'd', HOJE)
    assert rc == 2 and out['ignorados'] == 1


def _cli_com_relogio_congelado(src, dst, dia):
    codigo = ("import sys, time; "
              "time.strftime = lambda fmt, t=None: %r; "
              "from scripts import seed_base_study as sb; "
              "sys.exit(sb.main(sys.argv[1:]))") % (dia,)
    return subprocess.run([sys.executable, '-c', codigo, '--src', str(src),
                           '--dst', str(dst), '--exige-hoje'],
                          capture_output=True, text=True, cwd=str(RAIZ))


def test_cli_rc_e_json(tmp_path):
    src = tmp_path / 'src'
    _cache(src, 'frxEURUSD', FIXA)
    p = _cli_com_relogio_congelado(src, tmp_path / 'w', FIXA)
    assert p.returncode == 0 and json.loads(p.stdout)['copiados'] == 1


def test_cli_data_diferente_do_relogio_reprova(tmp_path):
    src = tmp_path / 'src'
    _cache(src, 'frxEURUSD', '2026-01-14')
    p = _cli_com_relogio_congelado(src, tmp_path / 'w', FIXA)
    assert p.returncode == 2 and json.loads(p.stdout) == {
        'copiados': 0, 'ignorados': 0, 'velhos': 1}


def test_ps1_contrato_opcional_e_fail_closed():
    ctl = (RAIZ / 'ops/host/controlador-ensaio1-live-demo.ps1'
           ).read_text(encoding='utf-8-sig')
    sup = (RAIZ / 'ops/host/supervisor_producao.ps1'
           ).read_text(encoding='utf-8-sig')
    assert "[string]$SeedBaseStudyDir=''" in ctl
    assert '$cfg.SeedBaseStudyDir=$SeedBaseStudyDir' in ctl
    i_trial = sup.index('$trial = New-TrialDir $Cfg.OutDir')
    i_seed = sup.index('seed_base_study.py')
    i_runner = sup.index("$runner = $Cfg.RepoDir")
    assert i_trial < i_seed < i_runner  # antes de qualquer runner
    bloco = sup[i_seed:i_runner]
    assert '-ne 0' in bloco and 'return 1' in bloco and '--exige-hoje' in bloco
