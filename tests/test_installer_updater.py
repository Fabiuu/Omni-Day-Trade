"""Testes do updater do instalador (installer/updater.py).

v22x35 (decisão registrada): instalador Inno + updater via GitHub
Releases. Cobre SOMENTE as funcoes puras (sem rede/IO externo):
versao, comparacao, parse de SHA256SUMS, verificacao de hash e
selecao de assets. Novo arquivo: nao edita teste antigo.
"""
import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'installer'))

import updater  # noqa: E402


class TestVersionTuple:
    def test_com_prefixo_v(self):
        assert updater.version_tuple('v1.2.3') == (1, 2, 3)

    def test_sem_prefixo(self):
        assert updater.version_tuple('0.10.5') == (0, 10, 5)

    def test_invalido(self):
        with pytest.raises(ValueError):
            updater.version_tuple('v22x35')
        with pytest.raises(ValueError):
            updater.version_tuple('')
        with pytest.raises(ValueError):
            updater.version_tuple('1.2')


class TestIsNewer:
    def test_mais_novo(self):
        assert updater.is_newer('v0.2.0', '0.1.9') is True
        assert updater.is_newer('v1.0.0', '0.99.99') is True

    def test_igual_ou_mais_velho(self):
        assert updater.is_newer('v0.1.0', '0.1.0') is False
        assert updater.is_newer('v0.1.0', '0.1.1') is False


class TestParseSha256sums:
    TEXTO = (
        'aaa111  OmniDayTrade-Setup-0.2.0.exe\n'
        '# comentario\n'
        '\n'
        'bbb222  *LEIA-ME.txt\n'
    )

    def test_encontra_setup(self):
        assert updater.parse_sha256sums(
            self.TEXTO, 'OmniDayTrade-Setup-0.2.0.exe') == 'aaa111'

    def test_nome_com_caminho(self):
        assert updater.parse_sha256sums(
            self.TEXTO, 'C:\\tmp\\OmniDayTrade-Setup-0.2.0.exe') == 'aaa111'

    def test_ausente_retorna_none(self):
        assert updater.parse_sha256sums(self.TEXTO, 'outro.exe') is None
        assert updater.parse_sha256sums('', 'x.exe') is None


class TestVerifySha256:
    def test_confere(self, tmp_path):
        p = tmp_path / 'a.bin'
        p.write_bytes(b'conteudo do setup')
        esperado = hashlib.sha256(b'conteudo do setup').hexdigest()
        assert updater.verify_sha256(str(p), esperado) is True
        assert updater.verify_sha256(str(p), esperado.upper()) is True

    def test_nao_confere(self, tmp_path):
        p = tmp_path / 'a.bin'
        p.write_bytes(b'a')
        assert updater.verify_sha256(str(p), '0' * 64) is False


class TestPickAssets:
    RELEASE = {
        'tag_name': 'v0.2.0',
        'assets': [
            {'name': 'OmniDayTrade-Setup-0.2.0.exe',
             'browser_download_url': 'https://example/setup.exe'},
            {'name': 'SHA256SUMS.txt',
             'browser_download_url': 'https://example/sums.txt'},
        ],
    }

    def test_ok(self):
        url, nome, sums = updater.pick_assets(self.RELEASE)
        assert url == 'https://example/setup.exe'
        assert nome == 'OmniDayTrade-Setup-0.2.0.exe'
        assert sums == 'https://example/sums.txt'

    def test_sem_setup(self):
        with pytest.raises(updater.UpdaterError):
            updater.pick_assets({'assets': [
                {'name': 'SHA256SUMS.txt',
                 'browser_download_url': 'https://example/sums.txt'}]})

    def test_sem_sums(self):
        with pytest.raises(updater.UpdaterError):
            updater.pick_assets({'assets': [
                {'name': 'OmniDayTrade-Setup-0.2.0.exe',
                 'browser_download_url': 'https://example/setup.exe'}]})
