"""Remocao do Stooq do DXY: o DXY nunca mais pede dx.f ao Stooq. Entra so pelos
fechamentos diarios do feed (>= 6) ou pelo FRED (fallback). Cobre o que
test_v22x36f_stooq_fng.py::test_indices_vies_e_risk_score e
::test_risk_context_texto_e_injetado_nas_5_llms cobriam via dx.f."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import aceite_1_live_demo as a1  # noqa: E402
import pytest  # noqa: E402
import engine.data.stooq_fng as sf  # noqa: E402


@pytest.fixture(autouse=True)
def _sem_rede(monkeypatch):
    monkeypatch.setattr(sf, '_get_diaria', lambda *a, **k: None)


def _csv(vals):
    linhas = ['Date,Open,High,Low,Close,Volume']
    for i, v in enumerate(vals):
        linhas.append('2026-11-%02d,1,1,1,%s,0' % (10 + i, v))
    return '\n'.join(linhas).encode()


def _fetch(urls):
    def f(url):
        urls.append(url)
        if 's=^' in url:
            return _csv([100, 101, 102, 103, 104, 110])
        if 'alternative' in url:
            return json.dumps({'data': [{'value': '72',
                                         'value_classification': 'Gr'}]}).encode()
        return None
    return f


def _semeia_fechamentos(work, valores):
    d = Path(work) / 'dxy-diario'
    d.mkdir(parents=True, exist_ok=True)
    closes = {'2026-11-%02d' % (10 + i): v for i, v in enumerate(valores)}
    (d / 'dxy_fechamento.json').write_text(json.dumps({'closes': closes}),
                                           encoding='utf-8')


def test_indices_stooq_dxy_sem_simbolo():
    assert sf.INDICES_STOOQ['DXY'] is None


def test_dxy_nunca_pede_dx_f_ao_stooq(tmp_path, monkeypatch):
    urls = []
    monkeypatch.setattr(sf, '_get', _fetch(urls))
    sf.stooq_indices_vies(tmp_path, agora=1000.0, fetch_fn=_fetch(urls))
    assert urls and not any('dx.f' in u for u in urls)


def test_sem_fechamentos_nem_fred_dxy_fica_de_fora(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, '_get', _fetch([]))
    vies = sf.stooq_indices_vies(tmp_path, agora=1000.0, fetch_fn=_fetch([]))
    assert 'DXY' not in vies
    assert vies == {'SP500': 1, 'NASDAQ100': 1, 'DAX': 1, 'NIKKEI225': 1}


def test_com_fechamentos_do_feed_dxy_entra_invertido(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, '_get', _fetch([]))
    _semeia_fechamentos(tmp_path, [100, 101, 102, 103, 104, 90])
    vies = sf.stooq_indices_vies(tmp_path, agora=1000.0, fetch_fn=_fetch([]))
    assert vies == {'SP500': 1, 'NASDAQ100': 1, 'DAX': 1,
                    'NIKKEI225': 1, 'DXY': -1}
    assert sf.risk_on_score(tmp_path, agora=1000.0, fetch_fn=_fetch([])) == 1.0


def test_texto_de_risco_mostra_dxy_com_fechamentos_do_feed(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, '_get', _fetch([]))
    monkeypatch.setenv('ODT_STOOQ_FNG', '1')
    _semeia_fechamentos(tmp_path, [100, 101, 102, 103, 104, 90])
    txt = a1._risk_context_texto(tmp_path)
    assert 'SP500 +1' in txt and 'DXY -1' in txt
    assert 'risk-on score +1.00' in txt
