"""Trava DEMO-only da entrada portatil da longa (sem broker, PC ou cofre)."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine.ops import real_config
from scripts import longa_demo_portatil as longa


def _args(tmp_path):
    return SimpleNamespace(work_root=str(tmp_path), db_path=str(tmp_path / 'db.sqlite'),
                           service='svc', username='usr', pin='VRTC123456',
                           llm_service='lsvc', llm_username='lusr',
                           synthetic_r100=False, universo_forex_25=True, symbols=None)


def _espiao():
    chamadas = []

    class SessaoEspiao:
        def __init__(self, **kw):
            chamadas.append(kw)

    return SessaoEspiao, chamadas


def test_factory_recusa_real_ativo_na_inicializacao(tmp_path):
    real_config.ativar(1, None, 'CR999', root=tmp_path)
    espiao, chamadas = _espiao()
    with pytest.raises(longa.RealRecusado):
        longa.session_factory_demo_only(_args(tmp_path), session_cls=espiao)
    assert chamadas == []


def test_factory_recusa_mesmo_com_clique_registrado(tmp_path):
    real_config.ativar(1, None, 'CR999', root=tmp_path)
    (tmp_path / 'real-sessao.json').write_text(json.dumps({'clique': 1}), encoding='utf-8')
    espiao, chamadas = _espiao()
    with pytest.raises(longa.RealRecusado):
        longa.session_factory_demo_only(_args(tmp_path), session_cls=espiao)
    assert chamadas == []


def test_factory_demo_quando_sem_config_real(tmp_path):
    espiao, chamadas = _espiao()
    args = _args(tmp_path)
    sess = longa.session_factory_demo_only(args, session_cls=espiao)
    assert type(sess) is espiao
    assert args.expected_env == 'demo'
    assert chamadas[0]['expected_environment'] == 'demo'
    assert chamadas[0]['account_pin'] == 'VRTC123456'


def test_factory_recusa_config_real_ativa_mesmo_invalida_de_proposito(tmp_path):
    # real_ativo true com parametros validos; o ponto e que NUNCA se tenta
    # 'corrigir' ou ignorar: qualquer REAL ativo e valido aborta.
    real_config.ativar(2, 10, 'CR999', root=tmp_path)
    with pytest.raises(longa.RealRecusado):
        longa.session_factory_demo_only(_args(tmp_path))


def test_bootstrap_resolve_engine_do_proprio_runner(tmp_path):
    # PR 529: com PYTHONPATH apontando para um engine isca e cwd fora
    # do repo, o script resolve engine da raiz do proprio runner.
    import os
    import subprocess
    import sys
    isca = tmp_path / 'isca' / 'engine'
    isca.mkdir(parents=True)
    (isca / '__init__.py').write_text(
        "raise RuntimeError('engine_isca')\n", encoding='utf-8')
    repo = Path(__file__).resolve().parents[1]
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1',
           'PYTHONPATH': str(tmp_path / 'isca')}
    r = subprocess.run(
        [sys.executable, str(repo / 'scripts' / 'longa_demo_portatil.py'),
         '--help'], cwd=str(tmp_path), capture_output=True, text=True,
        env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert 'engine_isca' not in (r.stdout + r.stderr)


def test_entrypoint_nao_oferece_opcao_de_ambiente():
    with pytest.raises(SystemExit):
        longa.monta_parser().parse_args(['--expected-env', 'real'])
    with pytest.raises(SystemExit):
        longa.monta_parser().parse_args(['--real'])


def _head(repo):
    import subprocess
    return subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                          capture_output=True, text=True, check=True).stdout.strip()


def _argv_base(tmp_path, repo):
    return ['--runner-root', str(repo), '--runner-commit', _head(repo),
            '--work-root', str(tmp_path), '--db-path', str(tmp_path / 'db.sqlite'),
            '--service', 'svc', '--username', 'usr', '--pin', 'VRTC123456',
            '--max-minutes', '210', '--stop-port', '49152']


def test_main_recusa_real_antes_de_qualquer_execucao(tmp_path):
    real_config.ativar(1, None, 'CR999', root=tmp_path)
    chamadas = []
    assert longa.main(_argv_base(tmp_path, Path('.').resolve()),
                      run_func=lambda *a: chamadas.append(a)) == 'real_recusado'
    assert chamadas == []


def test_main_bloqueia_commit_divergente(tmp_path):
    chamadas = []
    argv = _argv_base(tmp_path, Path('.').resolve())
    argv[argv.index('--runner-commit') + 1] = '0' * 40
    assert longa.main(argv, run_func=lambda *a: chamadas.append(a)) == 'runner_commit_divergente'
    assert chamadas == []


def test_main_bloqueia_porta_ocupada(tmp_path):
    import socket
    s = socket.socket()
    s.bind(('127.0.0.1', 49153))
    s.listen(1)
    try:
        argv = _argv_base(tmp_path, Path('.').resolve())
        argv[argv.index('--stop-port') + 1] = '49153'
        chamadas = []
        assert longa.main(argv, run_func=lambda *a: chamadas.append(a)) == 'stop_port_ocupada'
        assert chamadas == []
    finally:
        s.close()


def test_main_caminho_feliz_passa_perfil_fixo_sem_opcao_real(tmp_path):
    chamadas = []
    assert longa.main(_argv_base(tmp_path, Path('.').resolve()),
                      run_func=lambda *a: chamadas.append(a) or 'ok') == 'ok'
    cmd, work_root = chamadas[0]
    assert work_root == str(tmp_path)
    assert '--aceite1-live-demo' in cmd
    assert '--perfil-demo-96' in cmd
    assert not any('real' in a.lower() for a in cmd)


def test_main_grava_ciclo_noturno_na_auditoria(tmp_path):
    # Issue 342: a entrada portatil contorna o launcher continuo, que
    # era o unico chamador do ciclo das 02:30; sem chamar aqui, o
    # cerebro_auditoria.jsonl nunca gravava na DEMO longa.
    import sqlite3
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from engine.application.forex_demo_terminal import DDL
    from engine.execution.executor import INTENT_TABLE_SQL
    db = tmp_path / 'db.sqlite'
    conn = sqlite3.connect(str(db))
    conn.execute(DDL)
    conn.execute(INTENT_TABLE_SQL)
    conn.executescript(
        "CREATE TABLE signals(id, symbol, epoch, conta);"
        "CREATE TABLE decisions(id, signal_id, direction, payout,"
        " duration_s, stake, conta, approved);"
        "CREATE TABLE engine_state(key, value);"
        "INSERT INTO engine_state VALUES ('cut_epoch_signal_id', '0');")
    conn.commit()
    conn.close()
    (tmp_path / 'agents-memory').mkdir()
    depois = int(datetime(2027, 1, 10, 3, 30,
                          tzinfo=ZoneInfo('America/Sao_Paulo')).timestamp())
    assert longa.main(_argv_base(tmp_path, Path('.').resolve()),
                      run_func=lambda *a: 'ok',
                      agora_func=lambda: depois) == 'ok'
    linhas = (tmp_path / 'cerebro_auditoria.jsonl').read_text(
        encoding='utf-8').strip().splitlines()
    assert len(linhas) == 1
    registro = json.loads(linhas[0])
    assert registro['data_local'] == '2027-01-10'
    assert registro['ambiente'] == 'demo'
