import asyncio
import logging

import scripts.news_runtime_service as svc


def test_passo_off_por_default_nao_chama_nada(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_FXNEWSBIAS_FETCH', raising=False)
    from engine.data import fxnewsbias_fetch as fx
    monkeypatch.setattr(fx, 'ciclo', lambda *a, **k: (_ for _ in ()).throw(AssertionError('chamou')))
    asyncio.run(svc._fxnewsbias_passo(tmp_path, logging.getLogger('t'), lambda: 1.0))


def test_passo_on_chama_ciclo_na_pasta_e_nunca_levanta(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_FXNEWSBIAS_FETCH', '1')
    from engine.data import fxnewsbias_fetch as fx
    visto = []
    monkeypatch.setattr(fx, 'ciclo', lambda p, w, **k: visto.append((p, w, k)) or 'ok')
    asyncio.run(svc._fxnewsbias_passo(tmp_path, logging.getLogger('t'), lambda: 5.0))
    assert visto == [(tmp_path, tmp_path, {'agora': 5.0})]

    def boom(*a, **k):
        raise RuntimeError('x')
    monkeypatch.setattr(fx, 'ciclo', boom)
    asyncio.run(svc._fxnewsbias_passo(tmp_path, logging.getLogger('t'), lambda: 5.0))


def test_launcher_liga_fetch_no_servico_irmao_e_json_no_episodio(tmp_path, monkeypatch):
    import inspect
    from types import SimpleNamespace
    import scripts.launcher_demo_continuo as L
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts' / 'news_runtime_service.py').write_text('x')
    cfg = SimpleNamespace(runner_root=str(tmp_path), work_root=str(tmp_path / 'w'),
                          news_db=None, news_status=None)
    visto = {}

    class P:
        pass

    def popen(argv, **kw):
        visto.update(kw)
        return P()
    monkeypatch.setattr(L.subprocess, 'Popen', popen)
    proc, err = L._news_irmao_inicia(cfg)
    assert err is None and visto['env']['ODT_FXNEWSBIAS_FETCH'] == '1'
    src = inspect.getsource(L)
    assert "env['ODT_FXNEWSBIAS_JSON']" in src and "'fxnewsbias.json'" in src
