# coding: utf-8
"""v22n f9i / painel v5 (Driver 05:53, smoke do host): a API
readonly sob pythonw CAIA ao configurar o log do console
(stdout=None). Correcao no caminho CANONICO (decisão registrada: launcher
do teste = launcher do app final): ponto de entrada
engine/api/painel_readonly_main.py com log_config=None (sem console)
+ logging em arquivo no diretorio do trial.
"""
from contextlib import closing
import logging
import logging.config
import os
import sys

import socket
import subprocess
import urllib.request

import pytest

import engine.api.painel_readonly_main as prm
from engine.storage.db import connect

RAIZ_LAUNCHER = os.path.join('ops', 'painel', 'iniciar-painel.ps1')


def test_log_dict_sem_nenhum_streamhandler():
    cfg = prm._log_dict('x.log')
    for handler in cfg['handlers'].values():
        assert 'StreamHandler' not in handler['class']
    assert 'FileHandler' in cfg['handlers']['arquivo']['class']
    for log in ('uvicorn', 'uvicorn.error', 'uvicorn.access'):
        assert cfg['loggers'][log]['handlers'] == ['arquivo']


def test_log_funciona_com_stdout_stderr_none(tmp_path, monkeypatch):
    # A classe exata da falha sob pythonw: sys.stdout/sys.stderr None.
    monkeypatch.setattr(sys, 'stdout', None)
    monkeypatch.setattr(sys, 'stderr', None)
    alvo = str(tmp_path / 'painel-api.log')
    logging.config.dictConfig(prm._log_dict(alvo))
    logging.getLogger('uvicorn.error').info('subiu sem console')
    for h in logging.getLogger('uvicorn.error').handlers:
        h.flush()
    assert 'subiu sem console' in open(alvo, encoding='utf-8').read()


def test_main_chama_uvicorn_sem_log_config(tmp_path, monkeypatch):
    chamadas = {}
    class UvFalso:
        @staticmethod
        def run(app, **kw):
            chamadas['app'] = app
            chamadas['kw'] = kw
    monkeypatch.setattr(prm, 'uvicorn', UvFalso)
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
    assert prm.main(['--host', '127.0.0.1', '--port', '8123']) == 0
    assert chamadas['app'] == prm.APP_FACTORY
    assert chamadas['kw']['factory'] is True
    assert chamadas['kw']['log_config'] is None  # NUNCA toca no console
    assert chamadas['kw']['port'] == 8123
    # logging ja configurado para o arquivo do trial
    assert (tmp_path / prm.LOG_NOME).exists() or any(
        isinstance(h, logging.FileHandler)
        and str(tmp_path) in h.baseFilename
        for h in logging.getLogger('uvicorn').handlers)


def test_launcher_usa_entrypoint_canonico():
    src = open(RAIZ_LAUNCHER, encoding='utf-8-sig').read()
    assert "'-m','engine.api.painel_readonly_main'" in src
    # o uvicorn CLI (que morre sob pythonw) NAO e mais o caminho da API
    assert "'-m','uvicorn'" not in src


def test_main_redireciona_stdout_stderr_para_arquivo(tmp_path, monkeypatch):
    class UvFalso:
        @staticmethod
        def run(app, **kw):
            # depois do main, stdout/stderr NUNCA sao None (pythonw)
            assert sys.stdout is not None and sys.stderr is not None
            sys.stdout.write('caiu no arquivo\n')
            sys.stdout.flush()
    monkeypatch.setattr(prm, 'uvicorn', UvFalso)
    monkeypatch.setattr(prm, '_REDIRECT', None)
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
    assert prm.main(['--port', '0']) == 0
    assert 'caiu no arquivo' in (tmp_path / prm.LOG_NOME).read_text(
        encoding='utf-8')


def test_sobe_api_real_e_responde_health(tmp_path):
    # decisão registrada: sobe a API readonly PELO entrypoint canonico e
    # checa /health. Sem pythonw no Linux: o caso stdout/stderr=None
    # esta coberto nos testes acima; o Driver roda o real no host.
    db = tmp_path / 'trial.sqlite'
    with closing(connect(str(db))):
        pass  # conexao fechada explicita (decisão registrada): sem close o checkpoint WAL ocorre em GC arbitrario
    work = tmp_path / 'work'
    work.mkdir()
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        porta = s.getsockname()[1]
    env = dict(os.environ)
    env['OMNIDAYT_DB'] = str(db)
    env['OMNIDAYT_FOREX_ROOT'] = str(work)
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env['PYTHONPATH'] = raiz + os.pathsep + env.get('PYTHONPATH', '')
    proc = subprocess.Popen(
        [sys.executable, '-m', 'engine.api.painel_readonly_main',
         '--host', '127.0.0.1', '--port', str(porta)],
        cwd=raiz, env=env)
    try:
        pronto = False
        for _ in range(60):
            try:
                with urllib.request.urlopen(
                        'http://127.0.0.1:%d/health' % porta,
                        timeout=2) as resp:
                    import json as _json
                    corpo = _json.loads(resp.read().decode('utf-8'))
                    assert resp.status == 200
                    assert corpo['ok'] is True and corpo['readonly'] is True
                    pronto = True
                    break
            except Exception:
                if proc.poll() is not None:
                    raise AssertionError('API morreu ao subir')
                import time as _t
                _t.sleep(0.5)
        assert pronto, 'API nao respondeu /health em 30s'
        assert (work / prm.LOG_NOME).exists()  # log em arquivo no trial
    finally:
        proc.terminate()
        proc.wait(10)
