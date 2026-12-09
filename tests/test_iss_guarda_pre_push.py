"""Guarda pre-push do .iss (dica do dono, 03:37 09/12).

O ISCC (compilador Inno) so existe no Windows do host — a suite roda em
Linux, entao a prova local e a varredura estatica de
installer/update_dry.verifica_iss: nenhuma linha do .iss pode comecar
(apos espacos) com '#' a menos que seja uma diretiva ISPP valida na
coluna 0. E o equivalente local para a classe de erro que derrubou o
windows dry em 09/12 ("Unknown preprocessor directive" numa
continuacao de string Pascal iniciada por #13#10). Quando iscc existe no
ambiente, verifica_iss compila de verdade em vez de varrer.
"""
import importlib.util
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _carrega(nome, caminho):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


dry = _carrega('update_dry_iss', RAIZ / 'installer' / 'update_dry.py')

ISS = RAIZ / 'installer' / 'omni_day_trade.iss'


def test_iss_sem_linha_comecando_com_tralha_invalida():
    assert dry.verifica_iss(ISS) in ('iscc', 'scan')


def test_scan_flagra_tralha_indentada(tmp_path):
    mau = tmp_path / 'mau.iss'
    mau.write_text(
        "[Code]\nbegin\n  MsgBox('x' +\n    #13#10 + 'y', mbInformation, MB_OK);\nend.\n",
        encoding='utf-8')
    try:
        dry.verifica_iss(mau, iscc='')
    except dry.UpdateDryError as e:
        assert 'linha_4' in str(e)
    else:
        raise AssertionError('scan aceitou linha iniciando com # indentada')


def test_scan_aceita_diretivas_validas_na_coluna_0(tmp_path):
    bom = tmp_path / 'bom.iss'
    bom.write_text(
        '#define MyAppVersion "1.1.0"\n#ifndef X\n#define X "local"\n#endif\n'
        '[Setup]\nAppVersion={#MyAppVersion}\n',
        encoding='utf-8')
    assert dry.verifica_iss(bom, iscc='') == 'scan'
