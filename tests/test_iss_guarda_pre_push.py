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


def test_iss_do_repo_sem_tralha_scan_estatico():
    # Scan estatico forcado (iscc=''): deterministico em qualquer SO. O
    # auto-detect de iscc nao serve aqui — no runner Windows do CI o iscc
    # existe, mas installer\\payload\\* so existe apos build_payload.ps1,
    # entao o compile real morre antes de checar diretivas (falha de
    # ambiente, nao do .iss). O ramo de compile e coberto abaixo.
    assert dry.verifica_iss(ISS, iscc='') == 'scan'


def test_iscc_real_ok_retorna_iscc(monkeypatch):
    class R:
        returncode = 0
        stdout = ''
        stderr = ''
    monkeypatch.setattr('subprocess.run', lambda *a, **k: R())
    assert dry.verifica_iss(ISS, iscc='iscc-falso') == 'iscc'


def test_iscc_real_falha_levanta_com_primeira_linha(monkeypatch):
    class R:
        returncode = 1
        stdout = 'Error on line 9: boom\nsegunda linha\n'
        stderr = ''
    monkeypatch.setattr('subprocess.run', lambda *a, **k: R())
    try:
        dry.verifica_iss(ISS, iscc='iscc-falso')
    except dry.UpdateDryError as e:
        assert str(e) == 'iscc_falhou:Error on line 9: boom'
    else:
        raise AssertionError('verifica_iss aceitou iscc com rc=1')


def test_iscc_falha_real_de_compile_com_payload_presente(monkeypatch, tmp_path):
    # Dica do dono (04:08 09/12): rc!=0 por falha REAL de compile (a
    # classe do #13#10: 'Unknown preprocessor directive'), NAO por
    # payload ausente — a guarda nao pode virar falso verde quando o
    # payload existe. O payload presente e materializado no tmp_path; o
    # erro vem no stderr (o ramo stdout do teste acima ja e coberto).
    payload = tmp_path / 'payload'
    payload.mkdir()
    (payload / 'app.txt').write_text('x', encoding='utf-8')
    iss = tmp_path / 'ok.iss'
    iss.write_text('[Files]\nSource: "payload\\*"; DestDir: "{app}"\n',
                   encoding='utf-8')

    class R:
        returncode = 1
        stdout = ''
        stderr = 'Error on line 3: Unknown preprocessor directive\n'
    monkeypatch.setattr('subprocess.run', lambda *a, **k: R())
    try:
        dry.verifica_iss(iss, iscc='iscc-falso')
    except dry.UpdateDryError as e:
        assert str(e) == ('iscc_falhou:Error on line 3: '
                          'Unknown preprocessor directive')
    else:
        raise AssertionError(
            'guarda virou falso verde: iscc rc=1 com payload presente')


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
