# Bug 7: evidencia DRY gerada na propria instalacao (commit + conta do
# usuario), controlador com Python embeddable e marcador fora do app.
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.gerar_evidencia_dry_instalado import (comando_controlador,
                                                  instala_evidencia,
                                                  montar_env)

ROOT = Path(__file__).resolve().parents[1]
COMMIT = 'a' * 40
MOTOR = ['pythonw', 'launcher.py', '--service', 'svc-token',
         '--username', 'user-token', '--pin', 'PIN-NO-ARGV',
         '--llm-service', 'svc-llm', '--llm-username', 'user-llm']


def test_env_pin_so_por_env_e_perfil_do_launcher(tmp_path):
    env = montar_env({}, install_dir=tmp_path, out_dir=tmp_path / 'out',
                     motor=MOTOR, pin='PIN-SECRETO',
                     perfil_fixa={'ODT_X': '1'}, perfil_pool={'AI_Y': '2'})
    assert env['ODT_CFG_PIN'] == 'PIN-SECRETO'
    assert env['ODT_CFG_SERVICE'] == 'svc-token'
    assert env['ODT_CFG_LLM_USERNAME'] == 'user-llm'
    assert env['ODT_X'] == '1' and env['AI_Y'] == '2'
    assert env['ODT_RPC_DIR'].endswith('firewall-rpc')
    assert env['ODT_NEWS_CADEIA'] == '1'


def test_comando_controlador_layout_instalado_sem_pin(tmp_path):
    cmd = comando_controlador(tmp_path, tmp_path / 'out', COMMIT)
    ps = cmd[-1]
    assert '-Etapa Dry' in ps and '-UniversoForexCompleto' in ps
    assert "-PythonExe '" in ps and 'python.exe' in ps
    assert "-Pythonw '" in ps and 'pythonw.exe' in ps
    assert COMMIT in ps
    assert "'--clock-sync'" in ps
    assert 'PIN' not in ps
    # Bug 37: migracao = UMA tentativa; sem sinal com votos ja
    # fecha a evidencia (bug 36), relancar segura a producao.
    assert '-MaxAttempts 1' in ps
    ctrl = (Path(__file__).parent.parent / 'ops' / 'host'
            / 'controlador-ensaio1-live-demo.ps1').read_text(
                encoding='utf-8', errors='replace')
    assert '[int]$MaxAttempts=24' in ctrl
    assert 'MaxAttempts=$maxAttemptsCfg' in ctrl


def test_instala_evidencia_arquiva_legado_sem_apagar(tmp_path):
    canon = tmp_path / 'work' / 'evidence' / COMMIT[:12]
    canon.mkdir(parents=True)
    (canon / 'ensaio1-evidencia.zip').write_bytes(b'zip-novo')
    man = {'code_hash': COMMIT, 'zip_name': 'ensaio1-evidencia.zip',
           'symbol': 'frxEURJPY', 'status': 'dry_ok'}
    (canon / 'ensaio1-dry-evidence.json').write_text(json.dumps(man))
    destino = tmp_path / 'evidence'
    destino.mkdir()
    (destino / 'dry-evidence.json').write_text(json.dumps(
        {'code_hash': 'b' * 40, 'status': 'dry_ok'}))
    (destino / 'ensaio1-evidencia.zip').write_bytes(b'zip-legado')
    legado = instala_evidencia(
        tmp_path, canon / 'ensaio1-dry-evidence.json', agora=0)
    assert legado is not None and legado.is_dir()
    assert json.loads((legado / 'dry-evidence.json').read_text(
    ))['code_hash'] == 'b' * 40
    assert (legado / 'ensaio1-evidencia.zip').read_bytes() == b'zip-legado'
    assert json.loads((destino / 'dry-evidence.json').read_text(
    ))['code_hash'] == COMMIT
    assert (destino / 'ensaio1-evidencia.zip').read_bytes() == b'zip-novo'


def test_controlador_aceita_python_embed_e_rpc_fora_do_repo():
    ctl = (ROOT / 'ops' / 'host'
           / 'controlador-ensaio1-live-demo.ps1').read_text(
               encoding='utf-8-sig')
    assert "[string]$PythonExe=''" in ctl
    assert "[string]$Pythonw=''" in ctl
    assert '$pythonExeCfg=$PythonExe' in ctl  # captura pre dot-source
    assert '$cfg=@{Pythonw=$pythonwCfg;PythonExe=$pythonExeCfg;' in ctl
    assert "Join-Path $OutDir 'firewall-rpc'" in ctl


def test_gerador_e_controlador_aceitam_sem_sinal_com_votos():
    gerador = (ROOT / 'scripts' / 'gerar_evidencia_dry_instalado.py').read_text(
        encoding='utf-8')
    assert "'SEM_SINAL_NA_JANELA'" in gerador
    ctl = (ROOT / 'ops' / 'host'
           / 'controlador-ensaio1-live-demo.ps1').read_text(
               encoding='utf-8-sig')
    assert "SEM_SINAL_NA_JANELA'){" in ctl
    assert "--resultado-trial $resultadoTrial" in ctl
    assert "'--db-path'" in ctl
