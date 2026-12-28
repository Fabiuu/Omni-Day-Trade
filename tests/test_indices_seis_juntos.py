"""Seis indices juntos (S&P, Nasdaq, DAX, Nikkei, DXY, VIX): fontes
gratuitas sem chave (Stooq/FRED publico), fail-closed por fonte,
consumidos no vies/score risk-on/off e na saude do painel."""
import datetime as dt
import time

import engine.data.stooq_fng as sf
from engine.data import saude_fontes as sa

SEIS = {'SP500', 'NASDAQ100', 'DAX', 'NIKKEI225', 'DXY', 'VIX'}
SAUDE_SEIS = ['sp500', 'nasdaq100', 'dax', 'nikkei225', 'dxy_diario',
              'vix']


def _stooq_csv(vals):
    linhas = ['Date,Open,High,Low,Close,Volume']
    for i, v in enumerate(vals):
        linhas.append('2026-11-%02d,1,1,1,%s,0' % (10 + i, v))
    return ('\n'.join(linhas)).encode()


def _fred_csv(serie, vals):
    hoje = dt.date.today()
    base = hoje - dt.timedelta(days=len(vals) - 1)
    linhas = ['observation_date,%s' % serie] + [
        '%s,%s' % (base + dt.timedelta(days=i), v)
        for i, v in enumerate(vals)]
    return ('\n'.join(linhas)).encode()


def _fetch(urls, *, sem_dax=False, sem_ndq_stooq=False):
    def f(url):
        urls.append(url)
        if 's=^dax' in url:
            return None if sem_dax else _stooq_csv(
                [100, 101, 102, 103, 104, 110])
        if 's=^ndq' in url and sem_ndq_stooq:
            return None
        if 's=^' in url:
            return _stooq_csv([100, 101, 102, 103, 104, 110])
        if 'id=VIXCLS' in url:
            return _fred_csv('VIXCLS', [30, 29, 28, 27, 26, 20])
        if 'id=NASDAQ100' in url:
            return _fred_csv('NASDAQ100',
                             [20000, 20100, 20200, 20300, 20400, 21000])
        if 'id=DTWEXBGS' in url:
            return _fred_csv('DTWEXBGS', [100, 101, 102, 103, 104, 90])
        return None
    return f


def test_seis_juntos_vies_score_e_saude(tmp_path):
    agora = time.time()
    vies = sf.stooq_indices_vies(tmp_path, agora=agora,
                                 fetch_fn=_fetch([]))
    assert set(vies) == SEIS
    assert vies == {'SP500': 1, 'NASDAQ100': 1, 'DAX': 1,
                    'NIKKEI225': 1, 'DXY': -1, 'VIX': -1}
    # DXY/VIX invertidos: os seis contribuem +1
    assert sf.risk_on_score(tmp_path, agora=agora,
                            fetch_fn=_fetch([])) == 1.0
    saude = sa.avalia(tmp_path, SAUDE_SEIS, agora=agora + 1)
    assert {k: v['estado'] for k, v in saude.items()} == {
        k: 'OK' for k in SAUDE_SEIS}
    assert set(SAUDE_SEIS) <= set(sa.FONTES_PAINEL)
    assert set(SAUDE_SEIS) <= set(sa.DIARIAS)


def test_falha_de_uma_fonte_nao_derruba_as_outras(tmp_path):
    agora = time.time()
    vies = sf.stooq_indices_vies(tmp_path, agora=agora,
                                 fetch_fn=_fetch([], sem_dax=True))
    # DAX sem fonte gratuita alem do Stooq: fora, nunca inventado
    assert set(vies) == SEIS - {'DAX'}
    saude = sa.avalia(tmp_path, SAUDE_SEIS, agora=agora + 1)
    assert saude['dax']['estado'] == 'FALHA'
    assert all(saude[k]['estado'] == 'OK'
               for k in SAUDE_SEIS if k != 'dax')


def test_nasdaq_cai_para_fred_nasdaq100(tmp_path):
    urls = []
    vies = sf.stooq_indices_vies(
        tmp_path, agora=time.time(),
        fetch_fn=_fetch(urls, sem_ndq_stooq=True))
    assert vies.get('NASDAQ100') == 1
    assert any('id=NASDAQ100' in u for u in urls)
    assert not any('NASDAQCOM' in u for u in urls)


def test_stooq_morto_com_fallback_valido_nao_envenena_saude(tmp_path):
    # bug 14: Stooq sem resposta (timeout/desafio) com fallback
    # diario valido nao pode virar ATENCAO; a saude e o resultado
    # final. Segunda passada le o cache do fallback e o Stooq
    # falha de novo: segue OK.
    import json as _json
    agora = time.time()

    def f(url):
        if url.startswith('https://stooq.com/'):
            return None
        if 'id=SP500' in url:
            return _fred_csv('SP500', [7000, 7010, 7020, 7030, 7040, 7100])
        if 'id=NASDAQ100' in url:
            return _fred_csv('NASDAQ100',
                             [20000, 20100, 20200, 20300, 20400, 21000])
        if 'id=VIXCLS' in url:
            return _fred_csv('VIXCLS', [30, 29, 28, 27, 26, 20])
        if 'id=DTWEXBGS' in url:
            return _fred_csv('DTWEXBGS', [100, 101, 102, 103, 104, 90])
        if url.startswith('https://indexes.nikkei.co.jp/'):
            return _fred_csv('NIKKEI225',
                             [59000, 59100, 59200, 59300, 59400, 60000])
        if url.startswith('https://query1.finance.yahoo.com/'):
            base = int(agora) - 5 * 86400
            return _json.dumps({'chart': {'result': [{
                'timestamp': [base + i * 86400 for i in range(6)],
                'indicators': {'quote': [{'close': [
                    26000, 26100, 26200, 26300, 26400, 27000]}]}}]}}).encode()
        return None

    vies = sf.stooq_indices_vies(tmp_path, agora=agora, fetch_fn=f)
    assert set(vies) == SEIS
    saude = sa.avalia(tmp_path, SAUDE_SEIS, agora=agora + 1)
    assert {k: v['estado'] for k, v in saude.items()} == {
        k: 'OK' for k in SAUDE_SEIS}
    vies2 = sf.stooq_indices_vies(tmp_path, agora=agora + 3600,
                                  fetch_fn=f)
    assert set(vies2) == SEIS
    saude2 = sa.avalia(tmp_path, SAUDE_SEIS, agora=agora + 3601)
    assert {k: v['estado'] for k, v in saude2.items()} == {
        k: 'OK' for k in SAUDE_SEIS}


def test_sem_coleta_automatizada_cboe():
    for fontes, _faixa in sf.FONTES_DIARIAS.values():
        for url, _col, _nome in fontes:
            assert 'cboe' not in url.lower()
    assert 'id=VIXCLS&cosd={cosd}' in sf.FONTES_DIARIAS['VIX'][0][0][0]
    assert 'id=SP500&cosd={cosd}' in sf.FONTES_DIARIAS['SP500'][0][0][0]
    # DAX: nenhuma serie diaria inventada no FRED; fallback e o chart
    # publico do Yahoo (^GDAXI), Stooq segue primario
    assert sf.FONTES_DIARIAS['DAX'][0][0][2] == 'yahoo_chart'
    assert 'fred' not in sf.FONTES_DIARIAS['DAX'][0][0][0]


def test_vix_subindo_e_risk_off(tmp_path):
    def f(url):
        if 'id=VIXCLS' in url:
            return _fred_csv('VIXCLS', [20, 21, 22, 23, 24, 30])
        return None
    vies = sf.stooq_indices_vies(tmp_path, agora=time.time(),
                                 fetch_fn=f)
    assert vies == {'VIX': 1}
    assert sf.risk_on_score(tmp_path, agora=time.time(),
                            fetch_fn=f) == -1.0


def test_somente_cache_nao_registra_saude(tmp_path):
    def nulo(_url, **_kw):
        return None
    nulo.somente_cache = True
    assert sf.stooq_indices_vies(tmp_path, fetch_fn=nulo) == {}
    saude = sa.avalia(tmp_path, SAUDE_SEIS)
    assert all(v['estado'] == 'SEM_REGISTRO' for v in saude.values())
