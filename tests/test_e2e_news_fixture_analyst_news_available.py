"""Ponta a ponta offline: o launcher monta o env do runner com o news DB
no layout padrao do servico irmao; com um DB de fixture fresco nesse
caminho, a injecao do runner monta o pacote e o analyst_news vota
'available' com nota (confianca). Sem o DB, vota missing."""
import asyncio
import os
import sqlite3
import subprocess
from pathlib import Path

import scripts.aceite_1_live_demo as runner
from scripts.launcher_demo_continuo import _spawn_default
from tests.test_launcher_demo_continuo import _cfg
from engine.agents.team import build_team
from tests.test_forex_team_directional_optin import FakeLlmClient

NOW = 1_800_000_000


def _env_do_spawn(cfg, borda):
    vistos = {}

    def run_falso(argv, **kw):
        vistos.update(kw.get('env') or {})
        kw['stdout'].write(b'ok\n')
        kw['stdout'].flush()
        return subprocess.CompletedProcess(args=argv, returncode=0)
    _spawn_default(cfg, borda, run=run_falso)
    return vistos


def _fixture_db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.execute('CREATE TABLE source_items(source TEXT,link TEXT,title TEXT,'
              'published_epoch INTEGER,fetched_at INTEGER,attribution TEXT,'
              'PRIMARY KEY(source,link))')
    c.execute('INSERT INTO source_items VALUES(?,?,?,?,?,?)',
              ('federal_reserve', 'https://exemplo.test/fomc', 'FOMC',
               NOW - 1200, NOW - 600, 'Federal Reserve'))
    c.commit()
    c.close()


def _voto(monkeypatch, env):
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', env['ODT_FOREX_NEWS_DB'])
    ctx = {'symbol': 'frxEURUSD', 'duration_s': 900}
    runner._injeta_noticias_forex({'analyst_news': ctx}, 'frxEURUSD', NOW)
    client = FakeLlmClient(
        '{"direction":"CALL","confidence":0.6,"rationale":"fed"}')
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True)
    news = next(a for a in team if a.name == 'analyst_news')
    return asyncio.run(news.analyze_direction(None, ctx))


def test_com_db_do_layout_padrao_vota_available(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    env = _env_do_spawn(cfg, 900041)
    _fixture_db(Path(env['ODT_FOREX_NEWS_DB']))
    v = _voto(monkeypatch, env)
    assert v['status'] == 'available' and v['direction'] == 'CALL'
    assert v['confidence'] == 0.6


def test_sem_db_vota_missing(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    env = _env_do_spawn(cfg, 900042)
    v = _voto(monkeypatch, env)
    assert v['status'] == 'unavailable' and v['reason_code'] == 'missing'
