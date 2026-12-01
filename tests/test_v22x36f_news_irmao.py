# v22x36f (escopo item 2): NewsRuntime irmao do commit atual no
# launcher (nunca de review velho; lock de instancia unica; spawn
# nunca derruba o launcher) + alerta Erros do motor quando o fetch
# de noticias esta velho (>1h) ou falhou (1x/hora por fontes).
import json
import os
import sqlite3
import time
import types

import scripts.aceite_1_live_demo as runner
import scripts.launcher_demo_continuo as launcher


def _cfg(tmp_path, **kw):
    base = dict(runner_root=str(tmp_path), work_root=str(tmp_path),
                news_db='', news_status='')
    base.update(kw)
    return types.SimpleNamespace(**base)


def test_irmao_ausente_nao_derruba(tmp_path):
    proc, erro = launcher._news_irmao_inicia(_cfg(tmp_path))
    assert proc is None
    assert erro == 'news_runtime_ausente'


def test_irmao_spawn_do_commit_atual(tmp_path, monkeypatch):
    servico = tmp_path / 'scripts' / 'news_runtime_service.py'
    servico.parent.mkdir()
    servico.write_text('# servico\n', encoding='utf-8')
    capturado = {}

    class _Proc:
        def poll(self):
            return None

    def _popen(argv, **kw):
        capturado['argv'] = argv
        capturado['cwd'] = kw.get('cwd')
        return _Proc()

    monkeypatch.setattr(launcher.subprocess, 'Popen', _popen)
    cfg = _cfg(tmp_path, news_db='D:\\news.sqlite',
               news_status='D:\\news_status.json')
    proc, erro = launcher._news_irmao_inicia(cfg)
    assert erro is None
    assert launcher._news_irmao_vivo(proc) is True
    argv = capturado['argv']
    assert str(servico) in argv
    assert '--execute-approved-sources' in argv
    # db/status do cfg apontam para os MESMOS arquivos que o runner le
    assert argv[argv.index('--db') + 1] == 'D:\\news.sqlite'
    assert argv[argv.index('--status') + 1] == 'D:\\news_status.json'
    # root de lock/log fica DENTRO do work_root (instancia unica)
    root = argv[argv.index('--root') + 1]
    assert str(tmp_path) in root
    # stop-file proprio (PARAR TUDO nao toca em instancia alheia)
    assert 'STOP_NEWS_IRMAO' in argv[argv.index('--stop-file') + 1]
    assert capturado['cwd'] == str(tmp_path)


def test_irmao_spawn_falho_nao_derruba(tmp_path, monkeypatch):
    servico = tmp_path / 'scripts' / 'news_runtime_service.py'
    servico.parent.mkdir()
    servico.write_text('# servico\n', encoding='utf-8')

    def _popen_quebrado(argv, **kw):
        raise OSError('falhou')

    monkeypatch.setattr(launcher.subprocess, 'Popen', _popen_quebrado)
    proc, erro = launcher._news_irmao_inicia(_cfg(tmp_path))
    assert proc is None
    assert erro.startswith('news_spawn_falho:')


def _db_news_stale(tmp_path, idade_s=7200):
    db = tmp_path / 'news.sqlite'
    with sqlite3.connect(str(db)) as c:
        c.execute('CREATE TABLE source_items (source TEXT,'
                  ' fetched_at INTEGER)')
        c.execute('INSERT INTO source_items VALUES (?, ?)',
                  ('federal_reserve', int(time.time() - idade_s)))
    return str(db)


def test_alerta_news_velho_uma_vez_por_hora(tmp_path, monkeypatch):
    db = _db_news_stale(tmp_path)
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', db)
    monkeypatch.delenv('ODT_FOREX_NEWS_STATUS', raising=False)
    estado = {}
    agora = time.time()
    runner._alerta_news_velho(str(tmp_path), 'frxEURUSD', agora, estado)
    destino = tmp_path / 'invalid-responses.jsonl'
    linhas = destino.read_text(encoding='utf-8').splitlines()
    assert len(linhas) == 1
    rec = json.loads(linhas[0])
    assert rec['role'] == 'news_runtime'
    # frxEURUSD = EUR+USD: as DUAS fontes do par aparecem no alerta
    assert 'federal_reserve' in rec['body']
    assert 'ecb' in rec['body']
    # rate-limit: mesma hora NAO repete
    runner._alerta_news_velho(str(tmp_path), 'frxEURUSD',
                              agora + 100, estado)
    assert len(destino.read_text(encoding='utf-8').splitlines()) == 1
    # passada 1h, alerta de novo
    runner._alerta_news_velho(str(tmp_path), 'frxEURUSD',
                              agora + 3601, estado)
    assert len(destino.read_text(encoding='utf-8').splitlines()) == 2


def test_alerta_news_fresca_sem_alerta(tmp_path, monkeypatch):
    db = _db_news_stale(tmp_path, idade_s=60)  # fetch fresco (<1h)
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', db)
    monkeypatch.delenv('ODT_FOREX_NEWS_STATUS', raising=False)
    runner._alerta_news_velho(str(tmp_path), 'frxEURUSD', time.time(),
                              {})
    assert not (tmp_path / 'invalid-responses.jsonl').exists()


def test_alerta_sem_db_e_noop(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_FOREX_NEWS_DB', raising=False)
    runner._alerta_news_velho(str(tmp_path), 'frxEURUSD', time.time(),
                              {})
    assert not (tmp_path / 'invalid-responses.jsonl').exists()
