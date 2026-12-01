"""v22x37z: tooling do zip de release, guarda do token no cofre e o CLI
main() do updater (modo zip). Sem rede, sem Windows."""
import importlib.util
import sys
from pathlib import Path

import pytest

D = Path(__file__).resolve().parents[1] / 'installer'
sys.path.insert(0, str(D))
sys.path.insert(0, str(Path(__file__).parent))


def _load(nome):
    spec = importlib.util.spec_from_file_location(nome, D / (nome + '.py'))
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


UI = _load('update_inplace')
MZ = _load('make_update_zip')
GT = _load('guarda_token_repo')
UPD = _load('updater')
import test_v22x37z_update_inplace as T  # noqa: E402


def test_gera_zip_e_sha256sums_no_formato_do_updater(tmp_path):
    pay = tmp_path / 'pay'
    T._versao(pay, 'c' * 40, {'engine/a.py': 'x'}, '2.3.4')
    destino, h = MZ.gera(pay, tmp_path / 'saida')
    assert destino.name == 'omni-update-2.3.4-cccccccc.zip'
    sums = (tmp_path / 'saida' / 'SHA256SUMS.txt').read_text()
    assert UPD.parse_sha256sums(sums, destino.name) == h
    assert UPD.pick_zip_assets({'assets': [
        {'name': destino.name, 'url': 'z'},
        {'name': 'SHA256SUMS.txt', 'url': 's'}]})[1] == destino.name
    assert UI.NOME_ZIP_RE.match(destino.name)


def test_gera_recusa_payload_com_manifest_quebrado(tmp_path):
    pay = tmp_path / 'pay'
    T._versao(pay, 'c' * 40, {'engine/a.py': 'x'}, '2.3.4')
    (pay / 'app' / 'engine' / 'a.py').write_text('mudou')
    with pytest.raises(UI.UpdateError):
        MZ.gera(pay, tmp_path / 'saida')
    assert not (tmp_path / 'saida').exists()


def test_gera_recusa_version_invalida(tmp_path):
    pay = tmp_path / 'pay'
    T._versao(pay, 'c' * 40, {'engine/a.py': 'x'}, 'abc')
    with pytest.raises(UI.UpdateError):
        MZ.gera(pay, tmp_path / 'saida')


def test_guarda_token_vai_so_para_o_cofre(tmp_path):
    chamadas = []
    GT.guarda(lambda: ' segredo-fake ',
              lambda alvo, usuario, seg: chamadas.append((alvo, usuario, seg)))
    assert chamadas == [(UI.SERVICO_TOKEN_REPO, UI.USUARIO_TOKEN_REPO,
                         'segredo-fake')]
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(UI.UpdateError):
        GT.guarda(lambda: '  ', lambda *a: None)


def test_guarda_token_nao_usa_argv_env_nem_arquivo():
    src = (D / 'guarda_token_repo.py').read_text(encoding='utf-8')
    for proibido in ('argv', 'environ', 'getenv', 'open(', 'write_text',
                     'print(token', 'argparse'):
        assert proibido not in src, proibido
    assert 'getpass.getpass' in src


def test_main_padrao_continua_no_modo_setup(monkeypatch, tmp_path):
    chamado = {}
    monkeypatch.setattr(UPD, 'check_and_update',
                        lambda repo, d, token=None, log=print:
                        chamado.setdefault('setup', (repo, d, token)) and 0)
    monkeypatch.setenv('OMNIDAYT_GH_TOKEN', 'tok')
    UPD.main(['--install-dir', str(tmp_path)])
    assert chamado['setup'] == ('Fabiuu/Omni-Day-Trade', str(tmp_path), 'tok')


def test_main_modo_zip_usa_cofre_e_nao_env(monkeypatch, tmp_path):
    visto = {}

    def fake(repo, d, *, token, hooks, log=print):
        visto.update(token=token, hooks=sorted(hooks))
        return 0
    monkeypatch.setattr(UPD, 'check_and_update_zip', fake)
    monkeypatch.setitem(sys.modules, 'update_inplace', UI)
    monkeypatch.setattr(UI, 'token_do_cofre', lambda ler=None: 'do-cofre')
    monkeypatch.setenv('OMNIDAYT_GH_TOKEN', 'da-env-nao-pode')
    rc = UPD.main(['--install-dir', str(tmp_path), '--modo', 'zip'])
    assert rc == 0 and visto['token'] == 'do-cofre'
    assert visto['hooks'] == ['iniciar', 'objeto', 'parar', 'smoke']


def test_build_payload_copia_os_modulos_do_update():
    ps1 = (Path(__file__).resolve().parents[1] / 'installer'
           / 'build_payload.ps1').read_text(encoding='utf-8')
    for nome in ('update_inplace.py', 'update_hooks.py',
                 'make_update_zip.py', 'guarda_token_repo.py'):
        assert nome in ps1
