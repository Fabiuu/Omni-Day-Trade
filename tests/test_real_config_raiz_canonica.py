"""Pacote 5: real_config sem raiz nunca cai no cwd. 3 casos: com
OMNI_REAL_CONFIG_ROOT, sem ela mas com ODT_WORK_ROOT (o proprio work_root (real.json em <work_root>/config)) e
sem nada. LER sem raiz = REAL desligado; DESATIVAR/ATIVAR/nova_sessao levantam
alto; PARAR TUDO mostra a falha (503), nunca 'falhou, segue'."""
import json
import os
import urllib.error
import urllib.request

import pytest

from engine.application.forex_demo_stop_server import DemoStopServer
from engine.ops import real_config as rc


def _limpa(monkeypatch):
    monkeypatch.delenv('OMNI_REAL_CONFIG_ROOT', raising=False)
    monkeypatch.delenv('ODT_WORK_ROOT', raising=False)


def test_caso1_com_env_grava_na_raiz_do_env(tmp_path, monkeypatch):
    _limpa(monkeypatch)
    monkeypatch.setenv('OMNI_REAL_CONFIG_ROOT', str(tmp_path / 'c'))
    rc.ativar(10.0, 50.0, 'pin-x')
    assert (tmp_path / 'c' / 'config' / 'real.json').exists()
    assert rc.ativo_e_valido(rc.carregar())
    rc.desativar()
    assert rc.carregar()['real_ativo'] is False


def test_caso2_sem_env_com_work_root_usa_o_proprio_work_root(tmp_path, monkeypatch):
    _limpa(monkeypatch)
    monkeypatch.setenv('ODT_WORK_ROOT', str(tmp_path))
    rc.ativar(10.0, 50.0, 'pin-x')
    assert (tmp_path / 'config' / 'real.json').exists()
    rc.desativar()
    assert json.loads((tmp_path / 'config' / 'real.json').read_text())['real_ativo'] is False


def test_caso3_sem_nada_ler_desligado_e_escrever_levanta(tmp_path, monkeypatch):
    _limpa(monkeypatch)
    monkeypatch.chdir(tmp_path)
    cfg = rc.carregar()
    assert cfg['real_ativo'] is False and rc.ativo_e_valido(cfg) is False
    assert rc.clique_na_sessao() is False and rc.sessao_atual() is None
    assert rc.conf_min_ler() == (None, False)
    assert rc.confianca_permite_real(0.9)[0] is False
    for fn in (rc.desativar, rc.nova_sessao,
               lambda: rc.ativar(10.0, 50.0, 'pin-x')):
        with pytest.raises(rc.RaizRealAusente):
            fn()
    with pytest.raises(rc.RaizRealAusente):
        rc.main(['desativar-ao-reiniciar'])
    assert list(tmp_path.iterdir()) == []          # nada gravado no cwd


def test_caso3_parar_tudo_mostra_falha_503(tmp_path, monkeypatch):
    _limpa(monkeypatch)
    srv = DemoStopServer(bridge=None, host='127.0.0.1', port=0,
                         stop_file=tmp_path / 'STOP_DONO',
                         stop_timeout_s=5).start()
    try:
        req = urllib.request.Request(
            'http://127.0.0.1:%d/forex/demo/stop' % srv.port, method='POST',
            data=b'{}', headers={'Content-Type': 'application/json'})
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(req, timeout=5)
        corpo = json.loads(ei.value.read())
        assert ei.value.code == 503
        assert corpo['real_desativado'] == 'falhou:RaizRealAusente'
        assert (tmp_path / 'STOP_DONO').exists()     # a parada do motor valeu
    finally:
        srv.stop()
