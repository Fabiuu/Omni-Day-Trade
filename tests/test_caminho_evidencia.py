# o dono: o caminho da evidencia DRY e calculado por UMA funcao
# (launcher). O controlador do DRY e o instalador da tarefa nao carregam
# string propria. Testes novos; os antigos ficam como estao.
import subprocess
import sys
from pathlib import Path

import pytest

import scripts.launcher_demo_continuo as launcher

ROOT = Path(__file__).resolve().parents[1]
C = '62233300' + 'ab' * 16  # 40 hex


def test_caminho_e_deterministico_e_dentro_do_work_root(tmp_path):
    p = launcher.caminho_evidencia(tmp_path, C)
    assert p == tmp_path / 'evidence' / '62233300abab' / 'ensaio1-dry-evidence.json'
    assert launcher.caminho_evidencia(tmp_path, C.upper()) == p


@pytest.mark.parametrize('ruim', ['', None, 'abc', 'zz' * 20, '../' + 'a' * 20])
def test_commit_invalido_recusa(tmp_path, ruim):
    with pytest.raises(ValueError):
        launcher.caminho_evidencia(tmp_path, ruim)


def test_cli_imprime_o_mesmo_caminho_da_funcao(tmp_path):
    r = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts' / 'launcher_demo_continuo.py'),
                        '--imprime-caminho-evidencia', '--work-root', str(tmp_path),
                        '--runner-commit', C], capture_output=True, text=True, cwd=str(ROOT))
    assert r.stdout.strip() == str(launcher.caminho_evidencia(tmp_path, C))
    assert r.returncode == 0


def test_cli_commit_invalido_nao_imprime_caminho(tmp_path, capsys):
    assert launcher.main(['--imprime-caminho-evidencia', '--work-root', str(tmp_path),
                          '--runner-commit', 'xyz']) == 'config_invalid'
    assert capsys.readouterr().out.strip() == ''


def test_evidence_vazio_usa_o_caminho_da_funcao(tmp_path, monkeypatch):
    visto = {}

    def _loop(cfg):
        visto['ev'] = cfg.evidence_path
        return 'stop', []
    monkeypatch.setattr(launcher, 'loop_continuo', _loop)
    launcher.main(['--runner-root', str(tmp_path), '--runner-commit', C, '--work-root', str(tmp_path),
                   '--db-path', str(tmp_path / 'd.sqlite'), '--pin', 'DUMMY0000'])
    assert visto['ev'] == str(launcher.caminho_evidencia(tmp_path, C))


def test_evidence_explicito_continua_valendo(tmp_path, monkeypatch):
    visto = {}
    monkeypatch.setattr(launcher, 'loop_continuo', lambda cfg: (visto.setdefault('ev', cfg.evidence_path), [])[1:] and ('stop', []) or ('stop', []))
    launcher.main(['--runner-root', str(tmp_path), '--runner-commit', C, '--work-root', str(tmp_path),
                   '--db-path', str(tmp_path / 'd.sqlite'), '--evidence', str(tmp_path / 'x.json'),
                   '--pin', 'DUMMY0000'])
    assert visto['ev'] == str(tmp_path / 'x.json')


def test_controlador_e_instalador_usam_a_funcao_do_launcher_sem_string_duplicada():
    ctl = (ROOT / 'ops' / 'host' / 'controlador-ensaio1-live-demo.ps1').read_text(encoding='utf-8-sig')
    assert '--imprime-caminho-evidencia' in ctl and 'launcher_demo_continuo.py' in ctl
    assert "'evidence'" not in ctl and '\\evidence' not in ctl   # o padrao da pasta mora so no launcher
    assert '[Parameter(Mandatory=$true)][string]$WorkRoot' in ctl   # work-root explicito
    # Bug 7: o dot-source do supervisor sobrescreve $WorkRoot com o
    # default vazio dele; o controlador captura $workRootCfg antes e
    # usa a captura no caminho canonico (sem isso a copia da
    # evidencia falhava e o DRY aceito era reprovado no finally).
    assert '$workRootCfg=$WorkRoot' in ctl
    assert '--work-root $workRootCfg' in ctl
    assert '--work-root $RuntimeRoot' not in ctl
    assert 'Copy-Item -LiteralPath $zipPath' in ctl              # zip adjacente ao manifesto
    inst = (ROOT / 'scripts' / 'boot' / 'instala_tarefa_boot_v2.ps1').read_text(encoding='utf-8-sig')
    assert "[string]$Evidence = ''" in inst and 'evidence\\' not in inst
    py = (ROOT / 'scripts' / 'launcher_demo_continuo.py').read_text(encoding='utf-8')
    assert py.count("'evidence' / c[:12]") == 1       # definido em um unico lugar


def test_zip_adjacente_resolve_pela_validacao_no_caminho_canonico(tmp_path):
    # a validacao (checker) acha o zip ao lado do manifesto pelo zip_name:
    # manifesto e zip copiados para a pasta do caminho canonico continuam validos
    import json
    import shutil
    from scripts import check_ensaio1_live_demo as ck
    import zipfile
    saida = tmp_path / 'OutDir'
    saida.mkdir()
    z = saida / 'ensaio1-evidencia.zip'
    with zipfile.ZipFile(z, 'w') as zz:
        zz.writestr('x.txt', 'x')
    man = saida / 'ensaio1-dry-evidence.json'
    st, mot = ck.emite_dry_evidence(str(man), pin='DUMMY0000', code_hash=C, trial_id='t1', zip_path=str(z),
                                    stdout_rel='a/b.log', symbol='frxEURUSD')
    assert st == 'dry_evidence_emitida', mot
    canon = launcher.caminho_evidencia(tmp_path / 'work', C)
    canon.parent.mkdir(parents=True)
    shutil.copy(z, canon.parent / z.name)
    shutil.copy(man, canon)
    d = json.loads(canon.read_text())
    assert (canon.parent / d['zip_name']).is_file()
    assert ck._sha256_path(str(canon.parent / d['zip_name'])) == d['zip_sha256']
