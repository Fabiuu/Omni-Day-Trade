# coding: utf-8
"""v22n f9k (Driver 06:42, causa do aborto do teste 5 as 06:39:48;
decisão registrada): o wrapper canonico runner-wrapper-nonadmin.py CRIA
as pastas de que precisa (firewall-rpc do marcador + pasta do log) em
vez de depender do controlador - o archive recem-extraido nao tem
diretorios vazios e o ensaio 5 nao define ODT_RPC_DIR. Teste de
LARGADA LIMPA a partir de diretorio vazio.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys

RAIZ = pathlib.Path(__file__).resolve().parent.parent
WRAPPER = RAIZ / 'ops' / 'host' / 'runner-wrapper-nonadmin.py'


def _copiar_wrapper_fresco(destino):
    # archive recem-extraido: so o arquivo, SEM firewall-rpc ao lado.
    alvo = destino / 'ops' / 'host'
    alvo.mkdir(parents=True)
    shutil.copy2(WRAPPER, alvo / 'runner-wrapper-nonadmin.py')
    return alvo / 'runner-wrapper-nonadmin.py'


def _env_sem_rpc():
    env = dict(os.environ)
    env.pop('ODT_RPC_DIR', None)
    return env


def test_largada_limpa_cria_firewall_rpc_e_pasta_do_log(tmp_path):
    wrapper = _copiar_wrapper_fresco(tmp_path)
    log = tmp_path / 'logs-novos' / 'run.log'  # pasta NAO existe
    proc = subprocess.run(
        [sys.executable, str(wrapper), '--log', str(log)],
        capture_output=True, text=True, env=_env_sem_rpc(), timeout=60)
    # sem runner atras do --log: a parada esperada e a falta do rest,
    # DEPOIS do marcador - nunca FileNotFoundError de pasta.
    assert proc.returncode != 0
    assert 'RUNNER_SOURCE_REQUIRED' in proc.stderr
    assert 'FileNotFoundError' not in proc.stderr
    rpc = tmp_path / 'ops' / 'host' / 'firewall-rpc'
    assert rpc.is_dir()
    marcadores = list(rpc.glob('runner-privilege-*.json'))
    assert len(marcadores) == 1
    dados = json.loads(marcadores[0].read_text(encoding='utf-8'))
    assert dados['runner_is_admin'] is False
    assert dados['pid'] > 0


def test_largada_limpa_executa_runner_e_captura_log(tmp_path):
    wrapper = _copiar_wrapper_fresco(tmp_path)
    runner = tmp_path / 'mini_runner.py'
    runner.write_text("print('runner-vivo-ok')\n", encoding='utf-8')
    log = tmp_path / 'saida' / 'run.log'
    proc = subprocess.run(
        [sys.executable, str(wrapper), '--log', str(log), '--',
         str(runner)],
        capture_output=True, text=True, env=_env_sem_rpc(), timeout=60)
    assert proc.returncode == 0, proc.stderr
    # os 4 objetos de stream apontam pro log (contrato original intacto)
    assert 'runner-vivo-ok' in log.read_text(encoding='utf-8')


def test_wrapper_trecho_mkdir_no_canonico():
    src = WRAPPER.read_text(encoding='utf-8')
    assert 'rpc.mkdir(parents=True,exist_ok=True)' in src
    assert 'args.log.parent.mkdir(parents=True,exist_ok=True)' in src


def test_wrapper_watchdog_child_mesmo_log_sem_sobrescrita(tmp_path):
    # v22x2 (Driver 00:29, repro 34e7be8b): wrapper + watchdog + filho
    # no MESMO log - a linha final do wrapper ('fim da janela') cai no
    # FIM do arquivo e o comeco do log do filho fica intacto.
    wrapper = _copiar_wrapper_fresco(tmp_path)
    watchdog = RAIZ / 'scripts' / 'runner_watchdog.py'
    log = tmp_path / 'saida' / 'exec.log'
    wjsonl = tmp_path / 'watchdog.jsonl'
    proc = subprocess.run(
        [sys.executable, str(wrapper), '--log', str(log), '--',
         str(watchdog), '--log', str(wjsonl),
         '--child-log', str(log), '--',
         sys.executable, '-c',
         "print('RUNNER_FIRST_LINE');print('x' * 83);"
         "print('RUNNER_LAST_LINE')"],
        capture_output=True, text=True, env=_env_sem_rpc(), timeout=120)
    assert proc.returncode == 0, proc.stderr
    linhas = log.read_text(encoding='utf-8').splitlines()
    assert linhas[0] == 'RUNNER_FIRST_LINE'
    assert 'x' * 83 in linhas
    assert 'RUNNER_LAST_LINE' in linhas
    assert linhas[-1] == 'fim da janela: SystemExit codigo=0'
