"""news_runtime_service grava 'flags' (ODT_* logaveis) na fonte de saude news_servico."""
import json

import scripts.news_runtime_service as svc
from engine.data import saude_fontes as sf


class Log:
    def __init__(self):
        self.linhas = []

    def info(self, fmt, *a):
        self.linhas.append(fmt % a if a else fmt)


def test_flags_no_saude_sem_caminho_nem_segredo(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_TRADING_TIMES_CHECK', '1')
    monkeypatch.setenv('ODT_RELAY_HMAC_SECRET', 'valor-secreto-xyz')
    monkeypatch.setenv('ODT_WORK_ROOT', str(tmp_path))
    lg = Log()
    fl = svc._flags_passo(tmp_path, lg, lambda: 1000.0)
    assert fl['ODT_TRADING_TIMES_CHECK'] == '1'
    assert fl['ODT_ANTI_OVERFIT'] == 'ausente'
    p = sf.painel_saude(tmp_path, agora=1010.0, mercado_aberto=True)
    f = p['fontes']['news_servico']
    assert f['estado'] == 'OK' and f['flags']['ODT_TRADING_TIMES_CHECK'] == '1'
    blob = json.dumps(p) + ' '.join(lg.linhas)
    assert 'valor-secreto-xyz' not in blob and str(tmp_path) not in blob


def test_sem_work_root_so_loga(tmp_path):
    lg = Log()
    assert svc._flags_passo(None, lg, lambda: 1.0) is not None
    assert lg.linhas and not list(tmp_path.iterdir())


def test_helper_e_o_mesmo_do_launcher():
    import scripts.launcher_demo_continuo as l
    assert l.odt_efetivas is sf.odt_efetivas
