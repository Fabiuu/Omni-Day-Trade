"""v22x37zz21 (decisão registrada): o soak (launcher sem --news-db/--news-status)
passa a injetar no runner o banco e o status de noticias no layout do
servico irmao; caminho explicito de cfg continua mandando."""
import subprocess
from pathlib import Path

from scripts.launcher_demo_continuo import _news_caminhos, _spawn_default
from tests.test_launcher_demo_continuo import _cfg


def _env_do_spawn(cfg, borda):
    vistos = {}

    def run_falso(argv, **kw):
        vistos.update(kw.get('env') or {})
        kw['stdout'].write(b'ok\n')
        kw['stdout'].flush()
        return subprocess.CompletedProcess(args=argv, returncode=0)

    _spawn_default(cfg, borda, run=run_falso)
    return vistos


def test_soak_sem_news_db_recebe_caminhos_padrao_do_servico_irmao(tmp_path):
    cfg = _cfg(tmp_path)
    assert not getattr(cfg, 'news_db', None)
    env = _env_do_spawn(cfg, 900021)
    base = Path(cfg.work_root) / 'news-runtime' / 'news'
    assert env['ODT_FOREX_NEWS_DB'] == str(base / 'news.sqlite')
    assert env['ODT_FOREX_NEWS_STATUS'] == str(
        base / 'news_runtime_status.json')


def test_caminho_explicito_de_cfg_continua_valendo(tmp_path):
    cfg = _cfg(tmp_path, news_db='C:\\n\\a.sqlite',
               news_status='C:\\n\\s.json')
    env = _env_do_spawn(cfg, 900022)
    assert env['ODT_FOREX_NEWS_DB'] == 'C:\\n\\a.sqlite'
    assert env['ODT_FOREX_NEWS_STATUS'] == 'C:\\n\\s.json'
    assert _news_caminhos(cfg) == ('C:\\n\\a.sqlite', 'C:\\n\\s.json')
