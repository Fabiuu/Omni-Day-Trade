"""Pacote 7: checagem de update SOMENTE LEITURA (updater --checar) e aviso
na bandeja. Nao baixa asset, nao executa setup, nao toca update-status."""
import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / 'installer'))

import updater  # noqa: E402

TRAY = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(encoding='utf-8')


def _inst(tmp_path, versao='0.1.0'):
    (tmp_path / 'VERSION').write_text(versao, encoding='utf-8')
    return str(tmp_path)


def test_versao_nova_grava_aviso_sem_baixar_nem_instalar(tmp_path, monkeypatch):
    d = _inst(tmp_path)
    (tmp_path / 'work').mkdir()
    (tmp_path / 'work' / 'update-status.json').write_text('{"x":1}')
    chamadas = []
    monkeypatch.setattr(updater, '_http_get',
                        lambda *a, **k: chamadas.append(a) or b'')
    monkeypatch.setattr(updater.subprocess, 'Popen',
                        lambda *a, **k: chamadas.append('popen'))
    r = updater.checar_disponivel(
        'o/r', d, token='segredo-nao-grava', agora=1_800_000_000,
        fetch=lambda repo, token=None: {'tag_name': 'v0.2.0'})
    assert r == {'status': 'disponivel', 'versao': '0.2.0', 'atual': '0.1.0',
                 'ts': 1_800_000_000}
    gravado = (tmp_path / 'work' / 'update-disponivel.json').read_text()
    assert json.loads(gravado) == r and 'segredo' not in gravado
    assert chamadas == []                      # nada baixado/executado
    assert (tmp_path / 'work' / 'update-status.json').read_text() == '{"x":1}'
    assert not list((tmp_path / 'work').glob('*.tmp'))


def test_sem_versao_nova_remove_aviso_velho(tmp_path):
    d = _inst(tmp_path, '0.2.0')
    (tmp_path / 'work').mkdir()
    (tmp_path / 'work' / 'update-disponivel.json').write_text('{}')
    r = updater.checar_disponivel(
        'o/r', d, fetch=lambda repo, token=None: {'tag_name': 'v0.2.0'})
    assert r is None
    assert not (tmp_path / 'work' / 'update-disponivel.json').exists()
    assert updater.checar_disponivel(
        'o/r', d, fetch=lambda repo, token=None: {'tag_name': 'v0.1.0'}) is None


def test_erros_nao_mexem_no_aviso_anterior(tmp_path):
    d = _inst(tmp_path)
    (tmp_path / 'work').mkdir()
    (tmp_path / 'work' / 'update-disponivel.json').write_text('{"a":1}')

    def rede(repo, token=None):
        raise updater.UpdaterError('rede')
    with pytest.raises(updater.UpdaterError):
        updater.checar_disponivel('o/r', d, fetch=rede)
    with pytest.raises(updater.UpdaterError):
        updater.checar_disponivel(
            'o/r', d, fetch=lambda repo, token=None: {'tag_name': 'lixo'})
    assert (tmp_path / 'work' / 'update-disponivel.json').read_text() == '{"a":1}'
    with pytest.raises(updater.UpdaterError):
        updater.checar_disponivel('o/r', str(tmp_path / 'x'),
                                  fetch=rede)


def test_cli_tem_checar_e_modo_padrao_inalterado():
    src = (RAIZ / 'installer' / 'updater.py').read_text(encoding='utf-8')
    assert "'--checar'" in src and "default='setup'" in src


def test_tray_checa_no_boot_e_1x_por_dia_so_aviso():
    assert "'--checar'" in TRAY and 'update-disponivel.json' in TRAY
    assert '86400000' in TRAY and '$timerChecaUpd.Interval=120000' in TRAY
    assert 'Atualizacao disponivel: v' in TRAY
    # o instalar so ocorre no clique do menu (modo zip), nunca no timer
    i_tick = TRAY.index('$timerChecaUpd.add_Tick')
    i_fim = TRAY.index('$timerChecaUpd.Start()')
    assert "'--modo'" not in TRAY[i_tick:i_fim]
    assert TRAY.index('update-disponivel.json') < TRAY.index(
        '[System.Windows.Forms.Application]::Run()')
