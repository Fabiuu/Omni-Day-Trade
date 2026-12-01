"""Teste do scripts/empacota_runner.py (decisão registrada item 2): o MANIFEST
gerado tem que passar no _confere_manifesto do launcher e falhar fechado
(commit errado, hash errado, arquivo extra) - o erro do pacote 45de2ec/b369
v1 nao volta."""
import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    'empacota_runner', REPO / 'scripts' / 'empacota_runner.py')
empacota = importlib.util.module_from_spec(spec)
sys.modules['empacota_runner'] = empacota
spec.loader.exec_module(empacota)

COMMIT = 'a' * 40


def estagio_fake(tmp_path):
    # launcher real copiado: o script roda o checker DA ARVORE empacotada.
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts' / 'launcher_demo_continuo.py').write_bytes(
        (REPO / 'scripts' / 'launcher_demo_continuo.py').read_bytes())
    (tmp_path / 'motor.py').write_text('print(1)\n', encoding='utf-8')
    (tmp_path / 'dados').mkdir()
    (tmp_path / 'dados' / 'x.txt').write_text('oi\n', encoding='utf-8')
    (tmp_path / '__pycache__').mkdir()
    (tmp_path / '__pycache__' / 'lixo.pyc').write_bytes(b'0')
    return tmp_path


def test_manifest_no_formato_do_launcher_e_aceito_pelo_checker(tmp_path):
    raiz = estagio_fake(tmp_path)
    n = empacota.gera_manifesto(raiz, COMMIT)
    assert n == 3  # launcher + motor + dados/x.txt; __pycache__ fora
    linhas = (raiz / 'MANIFEST.sha256').read_text(encoding='utf-8').splitlines()
    assert linhas[0] == 'commit: ' + COMMIT
    assert len(linhas) == 4
    import hashlib
    esperado = {}
    for linha in linhas[1:]:
        h, p = linha.split('  ./')
        esperado[p] = h
        assert h == hashlib.sha256((raiz / p).read_bytes()).hexdigest()
    assert sorted(esperado) == [
        'dados/x.txt', 'motor.py', 'scripts/launcher_demo_continuo.py']
    bruto = (raiz / 'MANIFEST.sha256').read_bytes()
    assert bruto.startswith(b'commit: ') and bruto.endswith(b'\n')
    assert b'\r' not in bruto and not bruto.startswith(b'\xef\xbb\xbf')
    assert empacota.confere_com_launcher(raiz, COMMIT) is True


def test_checker_reprova_commit_divergente(tmp_path):
    raiz = estagio_fake(tmp_path)
    empacota.gera_manifesto(raiz, COMMIT)
    assert empacota.confere_com_launcher(raiz, 'b' * 40) is False


def test_checker_reprova_arquivo_extra_e_hash_errado(tmp_path):
    raiz = estagio_fake(tmp_path)
    empacota.gera_manifesto(raiz, COMMIT)
    (raiz / 'motor.py').write_text('print(2)\n', encoding='utf-8')
    assert empacota.confere_com_launcher(raiz, COMMIT) is False
    empacota.gera_manifesto(raiz, COMMIT)
    (raiz / 'COMMIT_SHA.txt').write_text(COMMIT + '\n', encoding='utf-8')
    assert empacota.confere_com_launcher(raiz, COMMIT) is False


def test_commit_invalido_recusado(tmp_path):
    with pytest.raises(ValueError):
        empacota.gera_manifesto(tmp_path, 'abc123')
