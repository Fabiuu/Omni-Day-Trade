"""Smoke offline dos comandos documentados da longa: invocacao real via
subprocesso (nao so chamada de funcao), negativas fail-closed com exit
nao zero e cadeia A/B mockada pelo orquestrador."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path


from engine.ops import real_config
from scripts.evidencia_harness import longa_demo_windows as roteiro

REPO = Path(__file__).resolve().parents[1]
ENV = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1',
       'PYTHONPATH': str(REPO)}


def _head():
    return subprocess.run(['git', '-C', str(REPO), 'rev-parse', 'HEAD'],
                          capture_output=True, text=True, check=True).stdout.strip()


def test_portatil_recusa_opcao_de_ambiente_exit_nao_zero():
    r = subprocess.run([sys.executable, 'scripts/longa_demo_portatil.py',
                        '--expected-env', 'real'], cwd=str(REPO),
                       capture_output=True, text=True, env=ENV)
    assert r.returncode == 2  # argparse: opcao de ambiente inexistente
    assert 'ModuleNotFoundError' not in (r.stdout + r.stderr)
    assert 'ImportError' not in (r.stdout + r.stderr)


def test_portatil_real_ativo_exit_um_sem_vazar(tmp_path):
    real_config.ativar(1, None, 'CR999', root=tmp_path)
    r = subprocess.run(
        [sys.executable, 'scripts/longa_demo_portatil.py',
         '--runner-root', str(REPO), '--runner-commit', _head(),
         '--work-root', str(tmp_path), '--db-path', str(tmp_path / 'db.sqlite'),
         '--service', 'svc', '--username', 'usr', '--pin', 'VRTC123456',
         '--max-minutes', '210', '--stop-port', '49154'],
        cwd=str(REPO), capture_output=True, text=True, env=ENV)
    assert r.returncode == 1
    # Linha EXATA na saida combinada: outra recusa com rc 1 nao passa.
    assert ('decisao=abortar motivo=real_recusado'
            in (r.stdout + r.stderr).splitlines())
    assert 'CR999' not in (r.stdout + r.stderr)
    assert 'ModuleNotFoundError' not in (r.stdout + r.stderr)
    assert 'ImportError' not in (r.stdout + r.stderr)


def _grade(agora):
    from datetime import datetime, timezone
    ep = ((int(agora) // 900) * 900) + 900
    return ep, datetime.fromtimestamp(ep, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _db(path, linhas):
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE IF NOT EXISTS order_intents'
                 ' (state TEXT, settle_profit TEXT)')
    conn.executemany('INSERT INTO order_intents VALUES (?, ?)', linhas)
    conn.commit()
    conn.close()


def test_orquestrador_cadeia_ab_mockada(tmp_path):
    db = tmp_path / 'db.sqlite'
    agora = 1_800_000_000
    _, iso = _grade(agora)
    chamadas = []

    def spawn(parte, fim):
        chamadas.append(parte)
        _db(db, {'A': [('settled', '1.00')], 'B': [('settled', '0.25')]}[parte])
        return 0

    rc = roteiro.main(['--janela', iso, '--runner-root', str(REPO),
                       '--runner-commit', _head(), '--work-root', str(tmp_path),
                       '--db-path', str(db), '--service', 'svc',
                       '--username', 'usr', '--pin', 'VRTC123456',
                       '--stop-port', '49155', '--pacote-sha256', 'e' * 64],
                      spawn=spawn, agora=agora)
    assert rc == 0 and chamadas == ['A', 'B']
    assert (tmp_path / 'resumo-longa.json').is_file()


def test_orquestrador_recusa_fim_de_semana_sem_spawn(tmp_path):
    # 2027-01-09 12:00 UTC e sabado: mercado forex fechado.
    chamadas = []
    rc = roteiro.main(['--janela', '2027-01-09T12:00:00Z',
                       '--runner-root', str(REPO), '--runner-commit', _head(),
                       '--work-root', str(tmp_path),
                       '--db-path', str(tmp_path / 'db.sqlite'),
                       '--service', 'svc', '--username', 'usr',
                       '--pin', 'VRTC123456', '--stop-port', '49155',
                       '--pacote-sha256', 'e' * 64],
                      spawn=lambda *a: chamadas.append(a) or 0,
                      agora=1799800000)
    assert rc == 1 and chamadas == []


def test_amostrador_concreto_devolve_metricas_do_proprio_processo():
    ram, cpu = roteiro._mem_cpu(os.getpid())
    assert ram is not None and ram > 0
    assert cpu is not None and cpu >= 0
