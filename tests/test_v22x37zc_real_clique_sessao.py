"""v22x37zc (decisão registrada): config REAL valida sozinha nunca compra REAL; so
com o clique registrado na sessao atual do launcher. Sem dinheiro, sem rede."""
import json
import types
import pytest
from engine.ops import real_config as rc
from engine.ops.real_executor import RealExecutor
import scripts.aceite_1_live_demo as ac


def _ativa(root, clique=True):
    rc.ativar(5, 20, 'CR555', root=root, now=1000)
    if clique:
        assert rc.registrar_clique(root)


def test_sem_sessao_nao_registra_clique(tmp_path):
    rc.ativar(5, 20, 'CR555', root=tmp_path, now=1000)
    assert rc.sessao_atual(tmp_path) is None
    assert rc.registrar_clique(tmp_path) is False
    assert rc.clique_na_sessao(tmp_path) is False


def test_config_valido_sem_clique_nao_vale(tmp_path):
    rc.nova_sessao(tmp_path)
    rc.ativar(5, 20, 'CR555', root=tmp_path, now=1000)   # config valido, sem clique
    assert rc.ativo_e_valido(rc.carregar(tmp_path))
    assert rc.clique_na_sessao(tmp_path) is False
    assert RealExecutor(root=tmp_path).clique_na_sessao() is False


def test_clique_na_sessao_vale(tmp_path):
    rc.nova_sessao(tmp_path)
    _ativa(tmp_path)
    assert rc.clique_na_sessao(tmp_path) is True


def test_nova_sessao_invalida_clique_e_desliga(tmp_path):
    rc.nova_sessao(tmp_path)
    _ativa(tmp_path)
    s1 = rc.sessao_atual(tmp_path)
    s2 = rc.nova_sessao(tmp_path)            # reinicio do launcher
    assert s1 != s2 and rc.sessao_atual(tmp_path) == s2
    assert rc.carregar(tmp_path)['real_ativo'] is False
    assert rc.clique_na_sessao(tmp_path) is False


def test_config_copiado_de_outra_sessao_nao_vale(tmp_path):
    rc.nova_sessao(tmp_path)
    _ativa(tmp_path)
    antigo_cfg = (tmp_path / 'config' / 'real.json').read_text()
    antigo_clique = (tmp_path / 'config' / 'real-clique.json').read_text()
    rc.nova_sessao(tmp_path)
    (tmp_path / 'config' / 'real.json').write_text(antigo_cfg)
    (tmp_path / 'config' / 'real-clique.json').write_text(antigo_clique)
    assert rc.ativo_e_valido(rc.carregar(tmp_path))
    assert rc.clique_na_sessao(tmp_path) is False


def test_nova_ativacao_exige_novo_clique(tmp_path):
    rc.nova_sessao(tmp_path)
    _ativa(tmp_path)
    rc.ativar(7, 30, 'CR555', root=tmp_path, now=2000)   # ativar de novo sem clique
    assert rc.clique_na_sessao(tmp_path) is False


def test_parar_tudo_desativa_e_apaga_clique(tmp_path):
    rc.nova_sessao(tmp_path)
    _ativa(tmp_path)
    rc.desativar(tmp_path)
    assert not (tmp_path / 'config' / 'real-clique.json').exists()
    assert rc.clique_na_sessao(tmp_path) is False


def test_arquivos_nao_guardam_pin_nem_segredo_da_sessao(tmp_path):
    rc.nova_sessao(tmp_path)
    _ativa(tmp_path)
    clique = (tmp_path / 'config' / 'real-clique.json').read_text()
    assert 'CR555' not in clique and 'pin' not in clique.lower()


def _args(root):
    return types.SimpleNamespace(service='svc', username='user', pin='VRTC999',
                                 work_root=str(root), synthetic_r100=False)


def test_factory_com_config_valido_sem_clique_nasce_demo_e_desliga(tmp_path):
    rc.nova_sessao(tmp_path)
    rc.ativar(5, 20, 'CR555', root=tmp_path, now=1000)
    a = _args(tmp_path)
    sess = ac._real_session_factory_clique(a)
    assert a.expected_env == 'demo' and a.pin == 'VRTC999'
    assert sess._DemoReadOnlySession__expected_env == 'demo'
    assert rc.carregar(tmp_path)['real_ativo'] is False


def test_factory_com_clique_na_sessao_nasce_real(tmp_path):
    rc.nova_sessao(tmp_path)
    _ativa(tmp_path)
    a = _args(tmp_path)
    ac._real_session_factory_clique(a)
    assert a.expected_env == 'real' and a.pin == 'CR555'


def test_factory_sem_nenhuma_config_demo(tmp_path):
    a = _args(tmp_path)
    ac._real_session_factory_clique(a)
    assert a.expected_env == 'demo'


def test_main_usa_a_factory_com_clique():
    import inspect
    assert 'session_factory=_real_session_factory_clique' in inspect.getsource(ac.main)


def test_launcher_gera_sessao_antes_do_stop_server_e_halt_se_falhar():
    import inspect
    from scripts import launcher_demo_continuo as L
    src = inspect.getsource(L)
    i = src.index('nova_sessao(cfg.work_root)')
    j = src.index('stop_srv, stop_erro = stop_server(cfg)')
    assert i < j
    assert 'real_sessao_indisponivel' in src


def test_rota_de_ativacao_registra_clique(tmp_path, monkeypatch):
    import urllib.request
    from engine.application.forex_demo_stop_server import DemoStopServer
    monkeypatch.setenv('OMNI_REAL_CONFIG_ROOT', str(tmp_path))
    rc.nova_sessao(tmp_path)
    srv = DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                         stop_file=tmp_path / 'STOP_DONO', stop_timeout_s=5).start()
    try:
        corpo = json.dumps({"stake_usd": "10", "limite_diario_usd": "50",
                            "account_pin": "CR1"}).encode()
        req = urllib.request.Request('http://127.0.0.1:%d/forex/real/activate' % srv.port,
                                     method='POST', data=corpo,
                                     headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200
        assert rc.clique_na_sessao(tmp_path) is True
    finally:
        srv.stop()


def test_stop_server_main_fixa_config_no_work_root():
    import inspect
    from engine.application import forex_demo_stop_server as m
    assert "OMNI_REAL_CONFIG_ROOT" in inspect.getsource(m.main)
