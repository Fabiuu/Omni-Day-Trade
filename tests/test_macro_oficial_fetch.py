import json
import os
import subprocess
import sys
from pathlib import Path

from engine.data import macro_oficial_fetch as mo
from engine.data import saude_fontes as sa

T0 = 1795997440.0
RAIZ = Path(__file__).resolve().parents[1]


def _bls(serie, v='4.1'):
    return json.dumps({'status': 'REQUEST_SUCCEEDED', 'Results': {'series': [
        {'seriesID': serie, 'data': [{'year': '2026', 'period': 'M10', 'value': v}]}]}}).encode()


EURO = json.dumps({'class': 'dataset', 'id': ['freq', 'unit', 'coicop', 'geo', 'time'],
                   'value': {'0': 2.1, '1': 2.0},
                   'dimension': {'time': {'category': {'index': {'2025-11': 0, '2025-12': 1}}}}}).encode()


def _http_ok(url, timeout_s=10.0):
    if 'eurostat' in url:
        return 200, EURO
    return 200, _bls(url.rsplit('/', 1)[-1])


def test_ok_grava_cache_com_data_de_acesso_aviso_e_atribuicao(tmp_path):
    r = mo.busca_e_grava(tmp_path, agora=T0, http=_http_ok, work_root=tmp_path)
    assert r == {'bls': 'ok', 'eurostat': 'ok'}
    b = json.loads((tmp_path / 'macro_bls.json').read_text())
    assert b['acessado_em'].startswith('2026-') and 'cannot vouch' in b['aviso']
    assert set(b['series']) == {'CUUR0000SA0', 'LNS14000000', 'CES0000000001'}
    e = json.loads((tmp_path / 'macro_eurostat.json').read_text())
    assert 'Eurostat' in e['fonte'] and e['hicp_ea_anual'][-1] == {'periodo': '2025-12', 'valor': 2.0}
    assert b['fora_da_decisao'] and e['fora_da_decisao']
    s = sa.avalia(tmp_path, ['bls', 'eurostat'], agora=T0 + 5)
    assert s['bls']['estado'] == s['eurostat']['estado'] == 'OK'


def test_uma_vez_por_dia_e_sem_nova_rede(tmp_path):
    n = []

    def http(url, timeout_s=10.0):
        n.append(url)
        return _http_ok(url)
    mo.busca_e_grava(tmp_path, agora=T0, http=http)
    assert len(n) == 4
    assert mo.busca_e_grava(tmp_path, agora=T0 + 3600, http=http) == {'bls': 'cedo', 'eurostat': 'cedo'}
    assert len(n) == 4
    assert mo.busca_e_grava(tmp_path, agora=T0 + 86401, http=http)['bls'] == 'ok'


def test_429_cooldown_sem_retry_e_nao_grava_cache(tmp_path):
    n = []

    def http(url, timeout_s=10.0):
        n.append(url)
        return 429, None
    r = mo.busca_e_grava(tmp_path, agora=T0, http=http, work_root=tmp_path)
    assert r == {'bls': 'erro_http', 'eurostat': 'erro_http'}
    assert len(n) == 2 and not (tmp_path / 'macro_bls.json').exists()
    r = mo.busca_e_grava(tmp_path, agora=T0 + 3600 * 5, http=http)
    assert r == {'bls': 'cooldown', 'eurostat': 'cooldown'} and len(n) == 2
    st = sa.avalia(tmp_path, ['bls'], agora=T0 + 1)['bls']
    assert st['estado'] == 'FALHA'


def test_json_invalido_e_fail_closed_e_independente(tmp_path):
    def http(url, timeout_s=10.0):
        if 'eurostat' in url:
            return 200, b'{lixo'
        return 200, _bls(url.rsplit('/', 1)[-1])
    r = mo.busca_e_grava(tmp_path, agora=T0, http=http, work_root=tmp_path)
    assert r == {'bls': 'ok', 'eurostat': 'invalido'}
    assert not (tmp_path / 'macro_eurostat.json').exists()


def test_valor_nao_finito_e_serie_trocada_sao_recusados():
    import pytest
    with pytest.raises(ValueError):
        mo.parse_bls(_bls('X', 'NaN').decode(), 'X')
    with pytest.raises(ValueError):
        mo.parse_bls(_bls('OUTRA').decode(), 'LNS14000000')


def test_flag_off_servico_nao_importa_nem_escreve(tmp_path):
    prog = ("import asyncio, sys, logging; sys.path.insert(0, %r);"
            "from scripts import news_runtime_service as s;"
            "asyncio.run(s._macro_oficial_passo(%r, logging.getLogger('x'), lambda: 1.0));"
            "print('engine.data.macro_oficial_fetch' in sys.modules)") % (str(RAIZ), str(tmp_path))
    env = {k: v for k, v in os.environ.items() if k != 'ODT_MACRO_OFICIAL_FETCH'}
    r = subprocess.run([sys.executable, '-B', '-c', prog], capture_output=True,
                       text=True, env=env, cwd=str(RAIZ))
    assert r.returncode == 0, (r.stderr or '')[-300:]
    assert r.stdout.strip().splitlines()[-1] == 'False'
    assert list(tmp_path.iterdir()) == []


def test_bls_mes_sem_dado_com_hifen_e_pulado():
    corpo = json.dumps({'status': 'REQUEST_SUCCEEDED', 'Results': {'series': [
        {'seriesID': 'S', 'data': [{'year': '2026', 'period': 'M10', 'value': '-'},
                                   {'year': '2026', 'period': 'M09', 'value': '4.2'}]}]}})
    assert mo.parse_bls(corpo, 'S') == [{'ano': 2026, 'periodo': 'M09', 'valor': 4.2}]
